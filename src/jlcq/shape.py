"""Volume, surface and size of a 3D model file: STL, OBJ, 3MF and STEP.

STL and OBJ files carry no unit. JLC3DP's form reads them as millimetres, and so does this module.
STEP needs a CAD kernel, the optional extra `step` (OpenCascade). The other formats need nothing.
"""
from __future__ import annotations

import io
import math
import re
import struct
import xml.etree.ElementTree as ET
import zipfile
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field
from functools import cache
from heapq import heappop, heappush
from itertools import chain, islice
from pathlib import Path
from typing import Iterable

from .gerbers import BAD_ZIP

Point = tuple[float, float, float]
Triangle = tuple[Point, Point, Point]
Box = tuple[Point, Point]

# The gap from which on JLC3DP's form always took two bodies for an assembly (2026-12-25), and it never did in an OBJ file.
# Closer ones passed at 0.5 mm (STL) and when they were touching or enclosed, but not always.
APART_MM = {".stl": 2.0, ".3mf": 0.5, ".obj": None}
FORMATS = (".stl", ".step", ".stp", ".obj", ".3mf")
MANY = 3_000_000        # pairs of bodies to compare, a second of work. Triangles that share no corners are bodies of their own
LARGE = 7_500_000       # points and triangles in a 3MF file with every copy counted, for some 5 million triangles
FLAT = 1e-9             # cm3: no more than rounding makes of a surface without a volume
UNITS = {"micron": 0.001, "millimeter": 1.0, "centimeter": 10.0, "inch": 25.4, "foot": 304.8, "meter": 1000.0}

LOOSE = ("The STEP file holds surfaces that belong to no solid. JLC3DP's form counts them in, as this does: the volume, and so the "
         "price, can be wrong. Remove them, or close them to a solid, before you order")
# At 0.1 rad between triangles a cylinder loses 0.17% of its volume. Free-form faces can come out flatter, without a sign of it.
ROUGH = ("The browser measures STEP files less exactly than JLC3DP's form: mostly within 0.2%, but parts with free-form surfaces "
         "can be further off. For the form's own figures, load an STL file or use the command line")


@dataclass
class Shape:
    volume_cm3: float
    area_cm2: float
    size_mm: tuple[float, float, float]
    problems: list[str] = field(default_factory=list)      # why the figures may be wrong
    bodies: int = 1         # several: JLC3DP's form calls the file an assembly and gives no price
    closed: bool = True


def read_shape(path: str | Path, data: bytes | None = None, step_meshes: list[int] | None = None) -> Shape:
    """Measure a model file. `data` replaces the file's content, for uploads that have no path. The browser has a CAD library
    of its own and passes a STEP file as `_step_meshes` takes it."""
    path = Path(path)
    kind = path.suffix.lower()
    if kind not in FORMATS:
        raise ValueError(f"{path.name}: use one of the types JLC3DP takes: {', '.join(FORMATS)}")
    if data is None:
        data = path.read_bytes()
    try:
        if step_meshes is not None:
            shape = _step_meshes(data, step_meshes)
        elif kind in (".step", ".stp"):
            shape = _step(data)
        else:
            shape = measure({".stl": _stl, ".obj": _obj, ".3mf": _3mf}[kind](data), APART_MM[kind])
        if shape.volume_cm3 < FLAT:
            raise ValueError("the model is flat, it has no volume")
        return shape
    except (KeyError, IndexError):
        raise ValueError(f"{path.name}: the file refers to a point or a part that isn't in it") from None
    except (ValueError, struct.error, ET.ParseError, *BAD_ZIP) as e:
        raise ValueError(f"{path.name}: {e}") from None


def measure(triangles: Iterable[Triangle], apart_mm: float | None = APART_MM[".stl"]) -> Shape:
    ids: dict[Point, int] = {}
    edges: dict[tuple[int, int], int] = {}
    volumes: dict[int, float] = {}       # by the first corner of the triangles
    area = 0.0
    for a, b, c in triangles:
        ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
        vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
        nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        area += math.sqrt(nx * nx + ny * ny + nz * nz)
        i, j, k = ids.setdefault(a, len(ids)), ids.setdefault(b, len(ids)), ids.setdefault(c, len(ids))
        # around the file's origin, like JLC: it matters for open meshes
        volumes[i] = volumes.get(i, 0.0) + a[0] * nx + a[1] * ny + a[2] * nz
        for p, q in ((i, j), (j, k), (k, i)):       # a closed skin runs along every edge once each way
            if p < q:
                edges[p, q] = edges.get((p, q), 0) + 1
            elif q < p:
                edges[q, p] = edges.get((q, p), 0) - 1
    if not ids:
        raise ValueError("no triangles in the file")
    if not math.isfinite(area):
        raise ValueError("a corner of the mesh isn't a number")
    points = list(ids)
    size = _tight_box(points)
    volume = sum(volumes.values())
    problems = []
    boxes, flipped = _bodies(points, edges, volumes)
    bodies = 1
    if apart_mm and len(boxes) > 1:
        bodies = _apart(boxes, apart_mm)
        if bodies < 2:
            problems.append(f"The file holds {len(boxes)} bodies{' close to or inside each other' if bodies else ''}. If JLC3DP's "
                            "form calls that an assembly, it gives no price until the file is split")
    if flipped is None:
        problems.append("The mesh has too many bodies to tell its hollow spaces from bodies that are inside out. JLC3DP's form "
                        "subtracts the volume of both, so the price is too low if there are any of the second kind")
    elif flipped:
        problems.append(f"{flipped} of the {len(boxes)} bodies in the mesh are inside out. Their volume is subtracted, as JLC3DP's "
                        "form does, so the price is too low. Repair the file before you order")
    if loose := sum(n != 0 for n in edges.values()):
        problems.append(f"The mesh isn't closed: {loose} of {len(edges)} edges belong to one side only or to faces "
                        "that point different ways. Its volume, and so the price, can be wrong. Repair it before you order")
    elif volume < 0:
        problems.append("The mesh is inside out (all faces point inwards)")
    return Shape(abs(volume) / 6e3, area / 200, size, problems, max(bodies, 1), closed=not loose)


def joined(count: int, pairs: Iterable[tuple[int, int]]) -> list[int]:
    """For each of `count` things the first one it hangs together with, directly or through others."""
    first = list(range(count))
    for i, j in pairs:
        while first[i] != i:
            first[i] = i = first[first[i]]
        while first[j] != j:
            first[j] = j = first[first[j]]
        if i < j:
            first[j] = i
        else:
            first[i] = j
    for n in range(count):      # `first` never points forwards
        first[n] = first[first[n]]
    return first


def _bodies(points: list[Point], edges: dict[tuple[int, int], int], volumes: dict[int, float]) -> tuple[list[Box], int | None]:
    """The boxes around the bodies of a mesh, and how many of these are inside out (None: too many to find out). The skin of
    a hollow space faces the other way too, but inside another body. An open mesh has no inside."""
    body = joined(len(points), edges)
    is_open = {body[i] for (i, _), n in edges.items() if n}
    corners: dict[int, list[Point]] = {}
    for b, point in zip(body, points):
        corners.setdefault(b, []).append(point)
    volume = dict.fromkeys(corners, 0.0)
    for n, v in volumes.items():
        volume[body[n]] += v
    outwards = sum(volumes.values())
    boxes = [_box(corners[b]) for b, v in volume.items() if v * outwards > 0 or v and b in is_open]
    inwards = [_box(corners[b]) for b, v in volume.items() if v * outwards < 0 and b not in is_open]
    if not inwards:
        return boxes, 0
    x = _longest(boxes)
    ahead, around, flipped, pairs = sorted(boxes, key=lambda box: -box[0][x]), [], [], 0
    for low, high in sorted(inwards, key=lambda box: box[0][x]):        # `around`: the bodies that are there at this x
        while ahead and ahead[-1][0][x] <= low[x]:
            around.append(ahead.pop())
        around = [box for box in around if box[1][x] >= low[x]]
        pairs += len(around)
        if pairs > MANY:
            return boxes, None
        if not any(a[0] <= low[0] and a[1] <= low[1] and a[2] <= low[2]
                   and high[0] <= b[0] and high[1] <= b[1] and high[2] <= b[2] for a, b in around):
            flipped.append((low, high))
    return boxes + flipped, len(flipped)


def _tight_box(points: list[Point]) -> Point:
    """The sides of the box that JLC3DP's form puts around a mesh: the upright one or, if it holds less, a turned one. The
    form doesn't always find the smallest. Its boxes for 175 files (2026-12-25) are those of the DiTO-14 method by Larsson
    and Kallberg, "Fast Computation of Tight-Fitting Oriented Bounding Boxes" (Game Engine Gems 2, 2011)."""
    def ends(axis: Point, among: list[Point]) -> tuple[Point, Point]:
        ax, ay, az = axis
        along = [ax * x + ay * y + az * z for x, y, z in among]
        return among[along.index(min(along))], among[along.index(max(along))]

    def span(axis: Point, among: list[Point]) -> float:
        low, high = ends(axis, among)
        return _dot(axis, high) - _dot(axis, low)

    axes = (1, 0, 0), (0, 1, 0), (0, 0, 1), (1, 1, 1), (1, 1, -1), (1, -1, 1), (1, -1, -1)
    pairs = [ends(axis, points) for axis in axes]
    outer = [p for pair in pairs for p in pair]
    upright = tuple(b[n] - a[n] for n, (a, b) in enumerate(pairs[:3]))

    # Two tetrahedra on a common base: the longest pair, the point farthest from its line, and the farthest on either side
    a, b = max(pairs, key=lambda pair: math.dist(*pair))
    c = max(outer, key=lambda p: math.hypot(*_normal(a, p, b)))
    best, axes = math.inf, None
    for p, q, r in [(a, b, c)] + [side for top in ends(_normal(a, b, c), outer) for side in ((a, b, top), (b, c, top), (c, a, top))]:
        up = _normal(p, q, r)
        if math.hypot(*up) <= 1e-9 * math.dist(a, b) ** 2:
            continue
        for edge in _minus(q, p), _minus(r, q), _minus(p, r):
            turned = [tuple(v / math.hypot(*axis) for v in axis) for axis in (edge, up, _cross(up, edge))]
            x, y, z = (span(axis, outer) for axis in turned)
            if x * y + y * z + z * x < best:
                best, axes = x * y + y * z + z * x, turned
    if axes:
        turned = tuple(span(axis, points) for axis in axes)
        if math.prod(turned) < math.prod(upright) * (1 - 1e-6):
            return turned
    return upright


def _dot(a: Point, b: Point) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a: Point, b: Point) -> Point:
    return a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]


def _minus(a: Point, b: Point) -> Point:
    return a[0] - b[0], a[1] - b[1], a[2] - b[2]


def _normal(a: Point, b: Point, c: Point) -> Point:
    """Upright on the triangle, and twice its area long."""
    return _cross(_minus(b, a), _minus(c, a))


def _box(points: list[Point]) -> Box:
    return tuple(min(p[n] for p in points) for n in range(3)), tuple(max(p[n] for p in points) for n in range(3))


def _longest(boxes: list[Box]) -> int:
    """The axis along which the boxes spread most, and so have the fewest others beside them."""
    return max(range(3), key=lambda n: max(high[n] for _, high in boxes) - min(low[n] for low, _ in boxes))


def _apart(boxes: list[Box], gap: float) -> int:
    """How many bodies, or groups of them, have at least `gap` mm between their boxes. 0: too many to find out."""
    x = _longest(boxes)
    y, z = (x + 1) % 3, (x + 2) % 3
    boxes = sorted(boxes, key=lambda box: box[0][x])
    starts = [low[x] for low, _ in boxes]
    ends = [bisect_left(starts, high[x] + gap) for _, high in boxes]        # the first box that is far enough along x
    if sum(ends) - len(boxes) * (len(boxes) + 1) // 2 > MANY:
        return 0

    def near():
        for i, (low, high) in enumerate(boxes):
            for j in range(i + 1, ends[i]):
                low2, high2 = boxes[j]
                if low2[y] - high[y] < gap and low[y] - high2[y] < gap and low2[z] - high[z] < gap and low[z] - high2[z] < gap:
                    yield i, j
    return len(set(joined(len(boxes), near())))


def _stl(data: bytes) -> Iterable[Triangle]:
    count = struct.unpack_from("<I", data, 80)[0] if len(data) >= 84 else 0
    if (binary := len(data) == 84 + 50 * count) or not re.search(rb"\bfacet\b", data[:2000]):
        if not binary and re.search(rb"\bFACET\b", data[:2000]):
            raise ValueError("JLC3DP's form can't read a text STL file in capitals. Save it as a binary one")
        if len(data) < 84 + 50 * count or not count:
            raise ValueError("not a complete STL file")
        for v in struct.iter_unpack("<12x9f2x", memoryview(data)[84:84 + 50 * count]):
            yield v[:3], v[3:6], v[6:]
        return
    data = re.sub(rb"solid\b[^\r\n]*?(?=[\r\n]|\sfacet\s+normal\s|\Z)", b"", data)      # a name can have any word in it
    corners = (tuple(map(float, m.groups())) for m in re.finditer(rb"vertex\s+(\S+)\s+(\S+)\s+(\S+)", data))
    for a in corners:
        b, c = next(corners, None), next(corners, None)
        if c is None:
            raise ValueError("not a complete STL file")
        yield a, b, c


def _obj(data: bytes) -> Iterable[Triangle]:
    points: list[Point] = []
    words = lambda line: line.partition(b"#")[0].split()
    lines = io.BytesIO(data.replace(b"\r\n", b"\n").replace(b"\r", b"\n"))
    for line in lines:
        entry = words(line) or [b""]
        while entry[0].rstrip(b"\\") in (b"v", b"f") and entry[-1].endswith(b"\\"):     # it goes on in the next line
            entry[-1:] = words(entry[-1][:-1] + b" " + next(lines, b""))
        word, *rest = entry
        if word == b"v":
            points.append(tuple(map(float, rest[:3])))
        elif word == b"f":
            face = [int(r.split(b"/")[0]) for r in rest]
            if 0 in face:           # they count from 1, or from -1 backwards
                raise IndexError
            yield from _cut([points[n - 1 if n > 0 else n] for n in face])


def _cut(corners: list[Point]) -> Iterable[Triangle]:
    """A face as triangles, along its shortest diagonals: the way JLC3DP's form cut a bent face. The face can be concave, so
    a corner is cut off only if it points outwards and no other corner lies in it."""
    if len(corners) < 4:
        if len(corners) == 3:
            yield tuple(corners)
        return
    if len(corners) == 4:       # many OBJ files have nothing else: the same as below, but quicker
        a, b, c, d = corners
        halves = ((d, a, b), (b, c, d)) if math.dist(b, d) <= math.dist(a, c) else ((a, b, c), (a, c, d))
        if _dot(_normal(*halves[0]), _normal(*halves[1])) > 0:
            yield from halves
            return
    up = tuple(map(sum, zip(*(_normal(corners[0], b, c) for b, c in zip(corners[1:], corners[2:])))))
    left = dict.fromkeys(range(len(corners)))           # the corners that aren't cut off yet, in order
    before, after, first = [len(left) - 1, *range(len(left) - 1)], [*range(1, len(left)), 0], 0
    ears: list[tuple[float, int, int, int]] = []        # the corners that point outwards, by the length of the cut
    inner: dict[int, list] = {}                         # the others, each with the ears that it lies in

    def look(n: int) -> None:
        a, c, waiting = before[n], after[n], inner.pop(n, [])
        if _dot(up, _normal(corners[a], corners[n], corners[c])) > 0:
            for ear in (math.dist(corners[a], corners[c]), n, a, c), *waiting:
                heappush(ears, ear)
        else:
            inner[n] = waiting

    @cache
    def sweep() -> tuple[list[float], list[int]]:
        """How far along the face each corner is, in the direction in which they spread most, and the corners in that order."""
        along = max(([_dot(_cross(up, axis), corner) for corner in corners] for axis in ((1, 0, 0), (0, 1, 0), (0, 0, 1))),
                    key=lambda values: max(values) - min(values))
        return along, sorted(range(len(corners)), key=along.__getitem__)

    def blocker(*ear: int) -> int | None:
        """A corner that lies in this ear."""
        if not inner:
            return None
        along, order = sweep()
        low, _, high = sorted(along[n] for n in ear)
        a, b, c = (corners[n] for n in ear)
        for n in order[bisect_left(order, low, key=along.__getitem__):bisect_right(order, high, key=along.__getitem__)]:
            if n in inner and all(_dot(up, _normal(p, q, corners[n])) > 0 for p, q in ((a, b), (b, c), (c, a))):
                return n
        return None

    def shortest() -> int:
        while ears:
            _, n, a, c = ear = heappop(ears)
            if n in left and (before[n], after[n]) == (a, c):       # it is still there, and so are its neighbours
                if (other := blocker(a, n, c)) is None:
                    return n
                inner[other].append(ear)
        return after[first]             # not a proper outline: any cut will do

    for n in left:
        look(n)
    while len(left) > 3:
        n = shortest()
        a, c = before[n], after[n]
        yield corners[a], corners[n], corners[c]
        del left[n]
        after[a], before[c] = c, a
        first = c if n == first else first
        for ear in inner.pop(n, ()):
            heappush(ears, ear)
        look(a)
        look(c)
    yield tuple(corners[n] for n in left)


CORE = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"
ELSEWHERE = "{http://schemas.microsoft.com/3dmanufacturing/production/2015/06}path"


class _Model:
    """Collects one .model part of a 3MF file while it is read. As a tree, a million triangles would take a gigabyte."""
    def __init__(self):
        self.unit, self.build = "millimeter", []
        self.points, self.faces, self.components = [], [], []       # what stands outside an object is nowhere
        self.objects = {}           # id: (points, faces, components)

    def start(self, tag, a):
        if not tag.startswith(CORE):
            return
        tag = tag[len(CORE):]
        if tag == "vertex":
            self.points.append((float(a["x"]), float(a["y"]), float(a["z"])))
        elif tag == "triangle":
            self.faces.append((int(a["v1"]), int(a["v2"]), int(a["v3"])))
            if min(self.faces[-1]) < 0:
                raise IndexError
        elif tag == "object":
            self.points, self.faces, self.components = self.objects[a["id"]] = [], [], []
        elif tag == "component":
            self.components.append(a)
        elif tag == "item":
            self.build.append(a)
        elif tag == "model":
            self.unit = a.get("unit", self.unit)

    def close(self):
        return self


def _3mf(data: bytes) -> Iterable[Triangle]:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        models = [i for i in z.infolist() if i.filename.lower().endswith(".model")]
        if sum(i.file_size for i in models) > 2 ** 29:
            raise ValueError("the 3MF file unpacks to more than 512 MB")
        parts = {"/" + i.filename: ET.fromstring(z.read(i), ET.XMLParser(target=_Model())) for i in models}
    main = next((n for n, model in parts.items() if model.build), None)
    if main is None:
        raise ValueError("the 3MF file has nothing on its build plate")
    scale, size = UNITS[parts[main].unit], 0

    def place(points, faces, transform):
        if not transform:
            return points, faces
        m = list(map(float, transform.split()))
        if _dot(_cross(m[:3], m[3:6]), m[6:9]) < 0:         # a mirrored copy: its faces would point inwards
            faces = [f[::-1] for f in faces]
        return [tuple(x * m[c] + y * m[3 + c] + z * m[6 + c] + m[9 + c] for c in range(3)) for x, y, z in points], faces

    def walk(name, a, depth=0):
        """The triangles of a build item or component as (points, index triples). `name`: the part of the file it stands in."""
        nonlocal size
        if depth > 20:
            raise ValueError("the 3MF file nests its parts in a circle")
        name = a.get(ELSEWHERE, name)
        points, faces, components = parts[name].objects[a["objectid"]]
        size += 100 + len(points) + len(faces)      # copies of copies add up quickly, even of nothing
        if size > LARGE:
            raise ValueError("the 3MF file has too many triangles or copies of its parts")
        for points, faces in chain([(points, faces)], *(walk(name, c, depth + 1) for c in components)):
            yield place(points, faces, a.get("transform"))

    for item in parts[main].build:
        for points, faces in walk(main, item):
            points = [tuple(scale * c for c in p) for p in points]
            for a, b, c in faces:
                yield points[a], points[b], points[c]


def _step(data: bytes) -> Shape:
    try:
        from OCP.Message import Message
        from OCP.IFSelect import IFSelect_ReturnStatus
        from OCP.STEPControl import STEPControl_Reader
    except ImportError as e:
        cure = "Install the extra `step`" if isinstance(e, ModuleNotFoundError) else (
            "It is installed, but this system lacks a library that it uses (on Debian and Ubuntu: `sudo apt update && "
            "sudo apt install -y libgl1`)")
        raise ValueError(f"reading STEP needs the CAD kernel ({e}). {cure}, export the part as STL, or give its volume and "
                         "size") from None
    import tempfile
    Message.DefaultMessenger_s().ChangePrinters().Clear()       # they write to stdout, into the middle of the JSON
    try:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "part.step"
            path.write_bytes(data)
            reader = STEPControl_Reader()
            if reader.ReadFile(str(path)) != IFSelect_ReturnStatus.IFSelect_RetDone:
                raise ValueError("not a readable STEP file")
            reader.TransferRoots()
            shape = reader.OneShape()
        if shape is None or shape.IsNull():
            raise ValueError("the STEP file holds no shape")
        return _measure_step(shape)
    except ValueError:
        raise
    except Exception as e:      # the kernel's own errors have no common class
        raise ValueError(f"the CAD kernel can't measure this STEP file ({e})") from None


def _measure_step(shape) -> Shape:
    """The calls and tolerances below give the figures of JLC3DP's form to the last digit it shows (2026-12-25). Others don't:
    the kernel's plain volume of a part with long splines is up to 25% off, and so are its triangles on some free-form faces."""
    from OCP.Bnd import Bnd_Box, Bnd_OBB
    from OCP.BRepBndLib import BRepBndLib
    from OCP.BRepGProp import BRepGProp
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.GProp import GProp_GProps
    from OCP.TopAbs import TopAbs_ShapeEnum
    from OCP.TopExp import TopExp_Explorer
    solids, explorer = 0, TopExp_Explorer(shape, TopAbs_ShapeEnum.TopAbs_SOLID)
    while explorer.More():
        solids += 1
        explorer.Next()
    loose = TopExp_Explorer(shape, TopAbs_ShapeEnum.TopAbs_FACE, TopAbs_ShapeEnum.TopAbs_SOLID).More()

    def turned(triangles: bool) -> Point:
        box = Bnd_OBB()
        BRepBndLib.AddOBB_s(shape, box, triangles, True, False)
        return 2 * box.XHSize(), 2 * box.YHSize(), 2 * box.ZHSize()

    volume, area, upright = GProp_GProps(), GProp_GProps(), Bnd_Box()
    BRepGProp.VolumePropertiesGK_s(shape, volume, 0.04)
    BRepMesh_IncrementalMesh(shape, 0.05, False, 0.5)
    BRepGProp.SurfaceProperties_s(shape, area, False, True)         # of the triangles
    BRepBndLib.AddOptimal_s(shape, upright, False, False)
    low, high = upright.CornerMin(), upright.CornerMax()
    size = min((high.X() - low.X(), high.Y() - low.Y(), high.Z() - low.Z()), turned(False), key=math.prod)
    if math.prod(rough := turned(True)) < 0.99 * math.prod(size):       # triangles find the angle of a part with long splines
        size = rough
    return Shape(abs(volume.Mass()) / 1000, area.Mass() / 100, size, [LOOSE] if loose else [], max(solids, 1), not loose)


def _step_meshes(data: bytes, meshes: list[int]) -> Shape:
    """A STEP file as the browser's CAD library reads it: triangles only, in one STL file. `meshes`: how many of them belong
    to each solid or, if they don't close, to each surface outside the solids."""
    if not any(meshes):
        raise ValueError("the STEP file holds no shape")
    triangles = list(_stl(data))
    shape, rest = measure(triangles, None), iter(triangles)
    each = [shape] if len(meshes) == 1 else [measure(islice(rest, n), None) for n in meshes if n]
    solids = sum(mesh.closed and mesh.volume_cm3 > FLAT for mesh in each)
    shape.bodies, shape.problems = max(solids, 1), [LOOSE] * (solids < len(meshes)) + [ROUGH]
    return shape
