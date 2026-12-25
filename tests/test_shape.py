"""Volume, surface, size and bodies of model files, against figures worked out by hand and what JLC3DP's form does."""
import json
import math
import re
import struct
import sys
import zipfile
from pathlib import Path

import pytest

from jlcq.shape import measure, read_shape
from make_test_parts import blocks, box, main, write_stl

CUBE = blocks([box(30, 30, 30)])


def approx(shape, volume, area, size, rel=1e-6):
    assert shape.volume_cm3 == pytest.approx(volume, rel=rel)
    assert shape.area_cm2 == pytest.approx(area, rel=rel)
    assert shape.size_mm == pytest.approx(size, rel=rel)


def test_generated_shapes(tmp_path):
    main(str(tmp_path), "cube-30", "void-5", "cup-2", "tube-60", "pair")
    assert set(json.loads((tmp_path / "shapes.json").read_text())) == {"cube-30", "void-5", "cup-2", "tube-60", "pair"}
    ring = 96 / 2 * math.sin(2 * math.pi / 96)          # area of a 96-sided circle of radius 1
    side = 2 * 96 * math.sin(math.pi / 96)              # and its outline
    for name, volume, area, size in (
            ("cube-30", 27, 54, (30, 30, 30)),
            ("void-5", 64 - 27, 6 * (16 + 9), (40, 40, 40)),                                     # a hollow space is empty
            ("cup-2", 64 - 3.6 * 3.6 * 3.8, 6 * 16 + 4 * 3.6 * 3.8, (40, 40, 40)),
            ("tube-60", (2.25 - 1.44) * ring * 6, 2 * (2.25 - 1.44) * ring + (1.5 + 1.2) * side * 6, (30, 30, 60))):
        shape = read_shape(tmp_path / f"{name}.stl")
        approx(shape, volume, area, size, rel=1e-5)      # STL keeps 7 digits
        assert not shape.problems and shape.bodies == 1, name


def test_the_form_measures_the_same(tmp_path):
    """What JLC3DP's form said on 2026-12-25 about 157 generated shapes, 24 of them at an angle: mm3, mm2 and the box."""
    form = json.loads((Path(__file__).parent / "data/form-measured.json").read_text())
    main(str(tmp_path), *form)
    for name, (volume, area, *size) in form.items():
        shape = read_shape(tmp_path / f"{name}.stl")
        assert (shape.volume_cm3 * 1000, shape.area_cm2 * 100) == pytest.approx((volume, area), rel=1e-5, abs=0.01), name
        assert sorted(shape.size_mm, reverse=True) == pytest.approx(size, abs=0.04), name


def block(x, y=0, z=0, size=20):
    return blocks([box(size, size, size, (x, y, z))])


BLOCK = block(0)


@pytest.mark.parametrize("name, tris, bodies", [        # what JLC3DP's form took for an assembly (2026-12-25) has several
    ("gap of 2", BLOCK + block(22), 2), ("gap of 20", BLOCK + block(40), 2), ("one apart, two overlapping", BLOCK + block(10) + block(50), 2),
    ("gap of 0.5", BLOCK + block(20.5), 1), ("touching", BLOCK + block(20), 1), ("overlapping", BLOCK + block(10, 10, 10), 1),
    ("one in a tray", blocks([box(40, 40, 20)], [box(30, 30, 18, (5, 5, 2))]) + block(15, 15, 5, size=10), 1),     # it did here, too
    ("one in a hollow", blocks([box(40, 40, 40)], [box(20, 20, 20, (10, 10, 10))]) + block(15, 15, 15, size=10), 1),
])
def test_separate_bodies(name, tris, bodies):
    shape = measure(tris)
    assert shape.bodies == bodies
    if name != "touching":        # they share corners, so there is one body only
        assert any("close to or inside" in w for w in shape.problems) == (bodies == 1)
    assert read_shape("a.obj", obj(tris)).bodies == 1 and not read_shape("a.obj", obj(tris)).problems


def flipped(tris):
    return [t[::-1] for t in tris]


def test_a_body_that_is_inside_out(monkeypatch):
    # The form measured both as 4.625 cm3, the difference, and called the second one an assembly (2026-12-25)
    near, far = measure(BLOCK + flipped(block(20.5, size=15))), measure(BLOCK + flipped(block(60, size=15)))
    assert near.volume_cm3 == far.volume_cm3 == pytest.approx(4.625)
    assert (near.bodies, far.bodies) == (1, 2) and "1 of the 2 bodies in the mesh are inside out" in near.problems[-1]
    row = [t for n in range(8) for t in block(n * 30) + flipped(block(n * 30 + (5 if n % 2 else 15), 5, 5, size=10))]
    assert "4 of the 12 bodies" in measure(row).problems[-1]          # every other one is a hollow space
    monkeypatch.setattr("jlcq.shape.MANY", 3)
    assert "too many bodies to tell" in measure(row).problems[-1]


def test_a_mesh_in_thousands_of_pieces():
    shape = measure(((n / 1e4, 0, 9), (20, n / 1e4, 9), (0, 20, n / 1e4)) for n in range(3000))
    assert shape.bodies == 1 and not shape.closed
    assert [w[:25] for w in shape.problems] == ["The file holds 3000 bodie", "The mesh isn't closed: 90"]


def ascii_stl(tris):
    facet = "facet normal 0 0 0\nouter loop\n" + "vertex %g %g %g\n" * 3 + "endloop\nendfacet\n"
    return ("solid x\n" + "".join(facet % tuple(c for p in t for c in p) for t in tris) + "endsolid x\n").encode()


def obj_file(points, faces):
    return "".join(["v %g %g %g\n" % p for p in points] + ["f " + " ".join(map(str, f)) + "\n" for f in faces]).encode()


def obj(tris, quads=False):
    points = sorted({p for t in tris for p in t})
    if quads:      # two triangles in a row share a side of the box
        faces = [(a, b, c, tris[i + 1][2]) for i, (a, b, c) in enumerate(tris) if i % 2 == 0]
    else:
        faces = tris
    return b"vn 0 0 1\n" + obj_file(points, [[f"{points.index(p) - len(points)}//1" for p in f] for f in faces])


def test_ascii_stl_and_obj():
    approx(read_shape("a.stl", ascii_stl(CUBE)), 27, 54, (30, 30, 30))
    approx(read_shape("a.STL", ascii_stl(CUBE)), 27, 54, (30, 30, 30))
    approx(read_shape("a.obj", obj(CUBE)), 27, 54, (30, 30, 30))
    approx(read_shape("a.obj", obj(CUBE, quads=True)), 27, 54, (30, 30, 30))
    with pytest.raises(ValueError, match="a point or a part that isn't in it"):
        read_shape("a.obj", obj_file([(0, 0, 0), (30, 0, 0), (0, 30, 0), (0, 0, 30)], [(0, 2, 1), (0, 1, 3), (0, 3, 2), (1, 2, 3)]))
    continued = obj(CUBE).replace(b"\nf ", b" # corner\r\nf \\\r\n ").replace(b" 30\n", b" \\\n30\n")
    for head in b"", b"# C:\\models\\\n", b"o part\\\nmtllib C:\\x\\\n":
        approx(read_shape("a.obj", head + continued), 27, 54, (30, 30, 30))
        approx(read_shape("a.obj", (head + continued).replace(b"\r\n", b"\n").replace(b"\n", b"\r")), 27, 54, (30, 30, 30))
    approx(read_shape("a.obj", obj(CUBE).replace(b"\nf ", b"\nf\\\n").replace(b"\nv ", b"\nv\\\n")), 27, 54, (30, 30, 30))
    for name in b"cube_vertex", b"vertex", b"vertex holder for a lamp", b"solid vertex 1 2 3", b"facet vertex tool holder":
        text = ascii_stl(CUBE).replace(b"solid x", b"solid " + name)
        for written in text, text.replace(b"\n", b"\r"), text.replace(b"\n", b" "), text.replace(b"\nvertex", b" vertex"), text + b"\n" * 10 ** 6:
            approx(read_shape("a.stl", written), 27, 54, (30, 30, 30))
    with pytest.raises(ValueError, match="in capitals"):       # "Failed to parse", says the form
        read_shape("a.stl", ascii_stl(CUBE).upper())


def prism(outline, height):
    """An OBJ file whose bottom and top are one face each"""
    n = len(outline)
    return obj_file([(x, y, z) for z in (0, height) for x, y in outline],
                    [range(n, 0, -1), range(n + 1, 2 * n + 1)] + [(k, k % n + 1, k % n + 1 + n, k + n) for k in range(1, n + 1)])


@pytest.mark.parametrize("first", range(8))
def test_obj_faces_with_many_corners(first):
    """Three outlines that a fan of triangles gets wrong, from every corner. The form says 28 and 88 for the U as well."""
    u = [(0, 0), (60, 0), (60, 60), (40, 60), (40, 20), (20, 20), (20, 60), (0, 60)]
    approx(read_shape("a.obj", prism(u[first:] + u[:first], 10)), 28, 88, (60, 60, 10))
    dart = [(0, 0), (30, 10), (0, 40), (10, 10)]
    dart = dart[first % 4:] + dart[:first % 4]
    outline = sum(math.dist(a, b) for a, b in zip(dart, dart[1:] + dart[:1]))
    approx(read_shape("a.obj", prism(dart, 100)), 40, 8 + outline, (30, 40, 100))
    star = [(r * math.cos(n * math.pi / 8), r * math.sin(n * math.pi / 8)) for n, r in enumerate([30, 12] * 8)]
    area, side = 16 * 30 * 12 * math.sin(math.pi / 8) / 2, math.dist(*star[:2])
    star = [(round(x, 9), round(y, 9)) for x, y in star[first:] + star[:first]]
    approx(read_shape("a.obj", prism(star, 100)), area / 10, area / 50 + 16 * side, (60, 60, 100), rel=1e-4)


@pytest.mark.parametrize("first", range(4))
def test_obj_face_that_is_bent(first):
    top = [5, 6, 7, 8]
    corners = [(0, 0, 0), (40, 0, 0), (40, 40, 0), (0, 40, 0), (0, 0, 20), (40, 0, 20), (40, 40, 40), (0, 40, 20)]
    bent = obj_file(corners, [(4, 3, 2, 1), top[first:] + top[:first], (1, 2, 6, 5), (2, 3, 7, 6), (3, 4, 8, 7), (4, 1, 5, 8)])
    approx(read_shape("a.obj", bent), 37.33333, 73.798, (40, 40, 40), rel=1e-5)          # as on the form


@pytest.mark.parametrize("header", [b"solid facet", b"FACET made"])
def test_binary_stl_that_starts_like_a_text_one(tmp_path, header):
    write_stl(CUBE, tmp_path / "a.stl")
    data = header.ljust(80) + (tmp_path / "a.stl").read_bytes()[80:]
    approx(read_shape("a.stl", data), 27, 54, (30, 30, 30))


def threemf(path, tris, unit="millimeter", transform="", nested=False):
    points = sorted({p for t in tris for p in t})
    core = 'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02"'
    production = 'xmlns:p="http://schemas.microsoft.com/3dmanufacturing/production/2015/06"'
    mesh = ('<object id="1" type="model"><mesh><vertices>' + "".join('<vertex x="%g" y="%g" z="%g"/>' % p for p in points)
            + "</vertices><triangles>" + "".join('<triangle v1="%d" v2="%d" v3="%d"/>' % tuple(map(points.index, t)) for t in tris)
            + "</triangles></mesh></object>")
    item = f'<item objectid="{2 if nested else 1}" transform="{transform}"/>'
    outer = ('<object id="2" type="model"><components><component objectid="1" p:path="/3D/Objects/part.model"/>'
             '<component objectid="1" p:path="/3D/Objects/part.model" transform="1 0 0 0 1 0 0 0 1 100 0 0"/></components></object>')
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("3D/3dmodel.model", f'<model unit="{unit}" {core} {production}><resources>{outer if nested else mesh}</resources>'
                                       f"<build>{item}</build></model>")
        if nested:
            z.writestr("3D/Objects/part.model", f"<model {core}><resources>{mesh}</resources><build/></model>")
    return path


def test_3mf_units_scale_and_nested_parts(tmp_path):
    f = tmp_path / "a.3mf"
    approx(read_shape(threemf(f, CUBE)), 27, 54, (30, 30, 30))
    approx(read_shape(threemf(f, blocks([box(1, 1, 1)]), unit="inch")), 2.54 ** 3, 6 * 2.54 ** 2, (25.4,) * 3)
    approx(read_shape(threemf(f, CUBE, transform="2 0 0 0 2 0 0 0 2 5 5 5")), 216, 216, (60, 60, 60))
    two = read_shape(threemf(f, CUBE, nested=True))
    approx(two, 54, 108, (130, 30, 30))
    assert two.bodies == 2
    ell = blocks([box(40, 20, 10), box(10, 20, 30)])
    mirrored = read_shape(threemf(f, ell, transform="-1 0 0 0 1 0 0 0 1 40 0 0"))
    approx(mirrored, 12, 40, (40, 20, 30))
    assert not mirrored.problems
    # The form took these for an assembly at 0.5 mm already, but not when they touched (2026-12-25)
    assert read_shape(threemf(f, BLOCK + block(20.5))).bodies == 2 and read_shape(threemf(f, BLOCK + block(20))).bodies == 1


def test_3mf_with_a_point_outside_every_object(tmp_path):
    f = threemf(tmp_path / "a.3mf", CUBE)
    with zipfile.ZipFile(f) as z:
        parts = {name: z.read(name) for name in z.namelist()}
    with zipfile.ZipFile(f, "w") as z:
        for name, part in parts.items():
            z.writestr(name, part.replace(b"<resources>", b'<resources><vertex x="1" y="1" z="1"/><component objectid="1"/>'))
    approx(read_shape(f), 27, 54, (30, 30, 30))


def test_3mf_that_grows_without_end(tmp_path, monkeypatch):
    f = tmp_path / "a.3mf"
    copies = "".join(f'<object id="{n}"><components>{f"""<component objectid="{n + 1}"/>""" * 10}</components></object>' for n in range(18))
    with zipfile.ZipFile(f, "w") as z:
        z.writestr("3D/3dmodel.model", '<model xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02"><resources>'
                                       f'{copies}<object id="18"/></resources><build><item objectid="0"/></build></model>')
    with pytest.raises(ValueError, match="a.3mf: .* too many triangles or copies"):
        read_shape(f)
    monkeypatch.setattr("jlcq.shape.LARGE", 1000)
    with pytest.raises(ValueError, match="a.3mf: .* too many triangles or copies"):         # points count as well
        read_shape(threemf(f, [((n, 0, 0), (n, 1, 0), (n, 0, 1)) for n in range(300)]))
    with zipfile.ZipFile(f, "w") as z:
        z.writestr("3D/3dmodel.model", "")
        z.infolist()[0].file_size = 2 ** 30
    with pytest.raises(ValueError, match="more than 512 MB"):
        read_shape(f)


def test_step(tmp_path):
    pytest.importorskip("OCP", exc_type=ImportError)
    from OCP.BRep import BRep_Builder
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer
    from OCP.TopoDS import TopoDS_Compound
    from OCP.gp import gp_Dir, gp_Pln, gp_Pnt

    def step(*shapes):
        both, make, writer = TopoDS_Compound(), BRep_Builder(), STEPControl_Writer()
        make.MakeCompound(both)
        for s in shapes:
            make.Add(both, s)
        writer.Transfer(both, STEPControl_AsIs)
        writer.Write(str(tmp_path / "a.step"))
        return read_shape(tmp_path / "a.step")

    def cube(x):
        return BRepPrimAPI_MakeBox(gp_Pnt(x, 0, 0), 20, 20, 20).Shape()

    data = Path(__file__).parent / "data"
    shape = read_shape(data / "drilled-block.step")
    approx(shape, 19.97876, 58.038, (40, 30, 20), rel=1e-5)      # all as JLC3DP's form measured them on 2026-12-25
    assert not shape.problems and shape.bodies == 1
    star = read_shape(data / "spline-star.step")                 # an extruded spline: the CAD kernel's plain volume is 33.21 cm3
    assert (star.volume_cm3, star.area_cm2) == pytest.approx((32.05176, 72.0182), rel=1e-4)
    assert sorted(star.size_mm) == pytest.approx([25, 44.68, 44.69], abs=0.02)
    assert step(cube(0), cube(20)).bodies == 2          # they touch
    face = BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(0, 0, 30), gp_Dir(0, 0, 1)), 0, 20, 0, 20).Face()
    extra = step(cube(0), face)                         # again the form's figures
    approx(extra, 10.285714, 28, (20, 20, 30))
    assert extra.bodies == 1 and "belong to no solid" in extra.problems[0]


def test_step_as_the_browser_reads_it(tmp_path):
    """Triangles of each solid and of each surface outside them, in one STL file"""
    def read(*meshes):
        write_stl(sum(meshes, []), tmp_path / "a.stl")
        return read_shape("a.step", (tmp_path / "a.stl").read_bytes(), [len(m) for m in meshes])

    top = block(0, z=30)[:1]
    one, two, extra = read(BLOCK), read(BLOCK, block(20)), read(BLOCK, top)
    assert (one.bodies, two.bodies, extra.bodies) == (1, 2, 1) and one.volume_cm3 == 8
    assert [len(s.problems) for s in (one, two, extra)] == [1, 1, 2] and "no solid" in extra.problems[0]
    assert "no solid" in read(BLOCK[1:]).problems[0]
    for stray in [], [((9, 9, 9),) * 3]:            # a surface that the library made nothing of, and one without an extent
        shape = read(BLOCK, stray)
        assert (shape.volume_cm3, shape.bodies, len(shape.problems)) == (8, 1, 2) and "no solid" in shape.problems[0]
    with pytest.raises(ValueError, match="holds no shape"):
        read([])


def test_flawed_step_files(capfd):
    pytest.importorskip("OCP", exc_type=ImportError)
    text = (Path(__file__).parent / "data/drilled-block.step").read_text()
    head, category, tail = text.partition("PRODUCT_RELATED_PRODUCT_CATEGORY")
    assert read_shape("a.step", (head + category + tail.replace("#7", "#9999", 1)).encode()).volume_cm3 == pytest.approx(19.97876)
    without = "\n".join(line for line in text.splitlines() if not re.match(r"#2\d\d\s*=", line))
    with pytest.raises(ValueError, match="^a.step: the CAD kernel can't measure"):
        read_shape("a.step", without.encode())
    assert not capfd.readouterr().out       # the kernel's own messages would break the JSON


def test_step_without_the_cad_kernel(monkeypatch):
    monkeypatch.setitem(sys.modules, "OCP.STEPControl", None)
    with pytest.raises(ValueError, match="Install the extra `step`"):
        read_shape("a.step", b"")

    class Broken:
        def __getattr__(self, name):
            raise ImportError("libGL.so.1: cannot open shared object file")
    monkeypatch.setitem(sys.modules, "OCP.STEPControl", Broken())
    with pytest.raises(ValueError, match="lacks a library"):
        read_shape("a.step", b"")


def test_a_broken_mesh_is_measured_like_the_form_does_and_reported():
    # JLC3DP's form measured an open 30 mm cube, this one, as 22.5 cm3 and 49.5 cm2 without a word (2026-12-25)
    far = next(t for t in CUBE if all(p[0] == 30 for p in t))
    shape = read_shape("a.stl", ascii_stl([t for t in CUBE if t is not far]))
    approx(shape, 22.5, 49.5, (30, 30, 30))
    assert "3 of 18 edges" in shape.problems[0]
    assert "inside out" in read_shape("a.stl", ascii_stl(flipped(CUBE))).problems[0]
    assert "isn't closed" in read_shape("a.stl", ascii_stl([CUBE[0][::-1], *CUBE[1:]])).problems[0]


@pytest.mark.parametrize("name,data", [
    ("a.stl", b""), ("a.stl", b"solid x\nendsolid x\n"), ("a.stl", b"x" * 80 + struct.pack("<I", 5) + b"x" * 50),
    ("a.stl", b"solid x\nfacet normal 0 0 0\nvertex 1 2 3\n"), ("a.stl", b"solid x\nfacet\n" + b"vertex 1 2 nan\n" * 3),
    ("a.stl", b"solid x\nfacet\n" + b"vertex 0.000 0.000 0.000\n" * 3), ("a.stl", bytes(80) + struct.pack("<I", 1) + bytes(50)),
    ("a.obj", b"f 1 2 3\n"), ("a.obj", b"v 1 2 3\n"), ("a.obj", b"v 0 0 0\nv 9 0 0\nv 9 9 0\nf 1 2 3\n"), ("a.3mf", b"not a zip"), ("a.gcode", b""),
])
def test_unusable_files_say_so(name, data):
    with pytest.raises(ValueError, match="^" + name.replace(".", r"\.")):
        read_shape(name, data)
