"""Detect the JLC PCB order options a board needs, from its KiCad design, its gerbers, or both.

    report = detect(["board.kicad_pcb"])            # or a gerber zip / folder, or both
    report.spec        # {"layers": 4, "size": "80x50", "finish": "enig", ...}  -> [pcb] job keys
    report.findings    # what each value is based on

Sources, most trusted first:
  1. the KiCad board file: stackup (thickness, mask/silk colour, finish, copper weights,
     materials, impedance, edge connector, castellated, edge plating), every via (size, drill,
     type, tenting / covering / plugging / filling / capping, backdrill), every pad (castellated,
     press-fit, countersink / counterbore), tracks, the board outline
  2. KiCad's gerber job file (.gbrjob), if it is in the gerber set
  3. the gerbers and drill files themselves: copper layer count, outline size, number of
     boards / designs, track widths, holes, vias and their pads, mask openings over vias,
     vias inside SMD pads, half holes on the board edge, gold fingers, copper over the edge,
     blind / buried / backdrill drill files

Anything that can't be read from the files (board outline tolerance, UL mark, packaging, ...)
stays at JLC's default and is listed in `report.choices`.
"""

from __future__ import annotations

import json
import math
import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from . import gerbers as G
from .pads import _sexpr

# JLC's "Min via hole size/diameter" choices: (hole, diameter for 1-2 layers, for 4+ layers)
VIA_TIERS = [(0.3, 0.4, 0.45), (0.25, 0.35, 0.4), (0.2, 0.3, 0.35), (0.15, 0.25, 0.3), (0.1, 0.2, 0.25)]
OZ_MM = 0.0347   # 1 oz copper

COLORS = {"green": "green", "red": "red", "yellow": "yellow", "blue": "blue", "white": "white",
          "black": "black", "purple": "purple", "matte black": "black", "matte green": "green"}
FINISHES = {"enig": "enig", "hasl": "hasl_leaded", "hal": "hasl_leaded", "hasl lead-free": "hasl_lead_free",
            "lead-free hasl": "hasl_lead_free", "hal lead-free": "hasl_lead_free", "lf hasl": "hasl_lead_free",
            "osp": "osp", "immersion gold": "enig", "enepig": "enig", "none": None, "": None}


@dataclass
class Finding:
    key: str
    value: object
    source: str          # design | job file | gerbers | default
    note: str = ""


@dataclass
class Report:
    spec: dict = field(default_factory=dict)
    findings: list[Finding] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    choices: list[str] = field(default_factory=list)     # options left to the user
    facts: dict = field(default_factory=dict)            # raw measurements

    def set(self, key: str, value, source: str, note: str = "", force: bool = False) -> None:
        if value is None:
            return
        if key in self.spec and not force:
            return
        self.spec[key] = value
        self.findings = [f for f in self.findings if f.key != key]
        self.findings.append(Finding(key, value, source, note))


# =========================================================================== geometry helpers

def _seg_dist(px, py, ax, ay, bx, by) -> float:
    dx, dy = bx - ax, by - ay
    L = dx * dx + dy * dy
    t = 0.0 if L == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L))
    return math.hypot(px - ax - t * dx, py - ay - t * dy)


def _chain(segs: list[tuple[float, float, float, float]], tol: float = 0.02) -> list[list[tuple[float, float]]]:
    """Join segments into polylines/loops (endpoints within tol)."""
    key = lambda x, y: (round(x / tol), round(y / tol))
    ends = defaultdict(list)                 # endpoint cell -> segment indices
    for i, (a, b, c, d) in enumerate(segs):
        ends[key(a, b)].append(i); ends[key(c, d)].append(i)
    used = [False] * len(segs)

    def take(x, y):
        kx, ky = key(x, y)
        for dx in (0, -1, 1):
            for dy in (0, -1, 1):
                for i in ends.get((kx + dx, ky + dy), ()):
                    if used[i]:
                        continue
                    a, b, c, d = segs[i]
                    if math.hypot(a - x, b - y) <= tol:
                        used[i] = True; return (c, d)
                    if math.hypot(c - x, d - y) <= tol:
                        used[i] = True; return (a, b)
        return None

    loops = []
    for i, (a, b, c, d) in enumerate(segs):
        if used[i]:
            continue
        used[i] = True
        path = [(a, b), (c, d)]
        while (nxt := take(*path[-1])) is not None:
            path.append(nxt)
        if math.hypot(path[0][0] - path[-1][0], path[0][1] - path[-1][1]) > tol:   # grow the other way
            back = [path[0]]
            while (nxt := take(*back[-1])) is not None:
                back.append(nxt)
            path = back[::-1] + path[1:]
        loops.append(path)
    return loops


def _area(poly) -> float:
    return 0.5 * sum(poly[i][0] * poly[i - 1][1] - poly[i - 1][0] * poly[i][1] for i in range(len(poly)))


def _inside(px, py, poly) -> bool:
    c = False
    n = len(poly)
    for i in range(n):
        x0, y0 = poly[i]; x1, y1 = poly[(i + 1) % n]
        if (y0 > py) != (y1 > py) and px < (x1 - x0) * (py - y0) / ((y1 - y0) or 1e-12) + x0:
            c = not c
    return c


def _bbox(pts):
    xs = [p[0] for p in pts]; ys = [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


@dataclass
class Outline:
    segs: list[tuple[float, float, float, float]]
    loops: list[list[tuple[float, float]]]
    boards: list[list[tuple[float, float]]]     # outer loops (one per board)

    _grid: dict | None = None
    _bb: tuple | None = None

    @property
    def bbox(self):
        if self._bb is None and self.segs:
            pts = [p for s in self.segs for p in ((s[0], s[1]), (s[2], s[3]))]
            self._bb = _bbox(pts)
        return self._bb

    def _index(self):
        if self._grid is None:
            g = defaultdict(list)
            for s in self.segs:
                for gx in range(int(min(s[0], s[2]) // 2) - 1, int(max(s[0], s[2]) // 2) + 2):
                    for gy in range(int(min(s[1], s[3]) // 2) - 1, int(max(s[1], s[3]) // 2) + 2):
                        g[(gx, gy)].append(s)
            self._grid = g
        return self._grid

    def dist(self, x, y) -> float:
        """Distance to the nearest outline segment (exact within ~2 mm, else >= 2)."""
        near = self._index().get((int(x // 2), int(y // 2)))
        if not near:
            return min((_seg_dist(x, y, *s) for s in self.segs), default=1e9)
        return min(_seg_dist(x, y, *s) for s in near)

    def near_edge(self, x, y) -> bool:
        """Within ~2 mm of an outline segment (cheap)."""
        return bool(self._index().get((int(x // 2), int(y // 2))))

    def inside(self, x, y) -> bool:
        """Inside the board: inside an outer loop and not inside a cut-out."""
        if not hasattr(self, "_lbb"):
            self._lbb = [(_bbox(l), l) for l in self.loops if len(l) > 3]
        n = sum(1 for (a, b, c, d), l in self._lbb if a <= x <= c and b <= y <= d and _inside(x, y, l))
        return n % 2 == 1


def _outline(segs) -> Outline:
    loops = [l for l in _chain(segs) if len(l) > 3 and math.hypot(l[0][0] - l[-1][0], l[0][1] - l[-1][1]) < 0.05]
    areas = [abs(_area(l)) for l in loops]
    outer = [l for l, a in zip(loops, areas)          # lines of no length make loops too
             if a > 1 and not any(b > a and _inside(*l[0], m) for m, b in zip(loops, areas))]
    return Outline(segs, loops, outer)


def _shape_segs(s: G.Shape) -> list[tuple[float, float, float, float]]:
    pts = s.pts or [(s.x0, s.y0), (s.x, s.y)]
    if s.kind == "region" and s.pts:
        pts = s.pts + [s.pts[0]]
    if s.kind == "flash":      # a circle flash on the outline layer (round board)
        r = s.w / 2
        pts = [(s.x + r * math.cos(a * math.pi / 16), s.y + r * math.sin(a * math.pi / 16)) for a in range(33)]
    return [(*pts[i], *pts[i + 1]) for i in range(len(pts) - 1)]


def _panel_pieces(out: Outline, cuts: list[tuple[float, float, float]], res: float = 0.25):
    """Split the board area into pieces separated by cut-outs and mouse-bite holes.

    Returns [(w, h, area_mm2, x0, y0)] per piece, largest first."""
    bb = out.bbox
    if not bb or not out.loops:
        return []
    x0, y0, x1, y1 = bb
    nx, ny = int((x1 - x0) / res) + 1, int((y1 - y0) / res) + 1
    if nx * ny > 4_000_000:
        res *= math.sqrt(nx * ny / 4_000_000)
        nx, ny = int((x1 - x0) / res) + 1, int((y1 - y0) / res) + 1
    edges = [(a, b) for l in out.loops for a, b in zip(l, l[1:] + l[:1])]
    grid = bytearray(nx * ny)
    for j in range(ny):                                   # scanline even-odd fill
        y = y0 + (j + 0.5) * res
        xs = sorted(ax + (y - ay) * (bx - ax) / (by - ay) for (ax, ay), (bx, by) in edges
                    if (ay > y) != (by > y))
        for a, b in zip(xs[0::2], xs[1::2]):
            i0, i1 = max(0, int((a - x0) / res + 0.5)), min(nx, int((b - x0) / res + 0.5))
            grid[j * nx + i0:j * nx + i1] = b"\x01" * max(0, i1 - i0)
    for cx, cy, r in cuts:                                # mouse bites: clear a disc around each hole
        rr = r + 0.4
        for j in range(max(0, int((cy - rr - y0) / res)), min(ny, int((cy + rr - y0) / res) + 1)):
            for i in range(max(0, int((cx - rr - x0) / res)), min(nx, int((cx + rr - x0) / res) + 1)):
                if math.hypot(x0 + (i + 0.5) * res - cx, y0 + (j + 0.5) * res - cy) <= rr:
                    grid[j * nx + i] = 0
    pieces = []
    for start in range(nx * ny):
        if grid[start] != 1:
            continue
        stack = [start]; grid[start] = 2
        n = 0; mi, mj, Mi, Mj = nx, ny, 0, 0
        while stack:
            k = stack.pop(); n += 1
            j, i = divmod(k, nx)
            mi, Mi, mj, Mj = min(mi, i), max(Mi, i), min(mj, j), max(Mj, j)
            for kk in (k - 1 if i else -1, k + 1 if i < nx - 1 else -1, k - nx, k + nx):
                if 0 <= kk < nx * ny and grid[kk] == 1:
                    grid[kk] = 2; stack.append(kk)
        pieces.append(((Mi - mi + 1) * res, (Mj - mj + 1) * res, n * res * res, x0 + mi * res, y0 + mj * res))
    return sorted(pieces, key=lambda p: -p[2])


def _sizes(sizes, tol: float) -> list[list[float]]:
    """The different board sizes; a board turned by 90 degrees has the same size."""
    out: list[list[float]] = []
    for s in map(sorted, sizes):
        if not any(abs(s[0] - o[0]) <= tol and abs(s[1] - o[1]) <= tol for o in out):
            out.append(s)
    return out


def _via_tier(hole: float, dia: float, layers: int) -> str:
    """Least restrictive JLC 'min via' choice that allows this hole and pad diameter."""
    for h, d2, d4 in VIA_TIERS:
        d = d2 if layers <= 2 else d4
        if hole >= h - 0.005 and dia >= d - 0.005:      # 0.29972 mm (11.8 mil) is a 0.3 mm hole
            return f"{h:g}/{d:g}"
    h, d2, d4 = VIA_TIERS[-1]
    return f"{h:g}/{d2 if layers <= 2 else d4:g}"


def _oz(mm: float) -> float:
    oz = mm / OZ_MM
    for v in (0.5, 1, 2, 2.5, 3.5, 4.5):
        if abs(oz - v) <= 0.2 * v:
            return v
    return round(oz * 2) / 2


def _thickness(mm: float) -> float:
    """The nearest of JLC's choices; a stackup adds up to 1.61 mm etc."""
    return min((0.4, 0.6, 0.8, 1.0, 1.2, 1.6, 2.0), key=lambda t: abs(t - mm))


def _norm_color(c: str) -> str | None:
    c = (c or "").strip().lower()
    if c in ("not specified", "none", ""):
        return None
    return COLORS.get(c, c.replace(" ", "_"))


def _norm_finish(f: str) -> str | None:
    f = (f or "").strip().lower()
    if f in FINISHES:
        return FINISHES[f]
    if "enig" in f or "gold" in f:
        return "enig"
    if "osp" in f:
        return "osp"
    if "free" in f and ("hasl" in f or "hal" in f):
        return "hasl_lead_free"
    if "hasl" in f or "hal" in f:
        return "hasl_leaded"
    return None


def _set_finish(rep: Report, name: str, src: str) -> None:
    value = _norm_finish(name)
    if "finish" in rep.spec or name.strip().lower() in ("", "none", "not specified"):
        return
    if value is None or re.search(r"hard|enepig", name, re.I):
        rep.facts["finish_unset"] = name              # detect() warns
    rep.set("finish", value, src, f"copper finish '{name}'")


def _base_material(materials: list[str]) -> tuple[str, str]:
    """(base material, TG) from the dielectric material names."""
    names = " ".join(materials).lower()
    if re.search(r"polyimide|\bpi\b|kapton|flex", names):
        return "flex", ""
    if re.search(r"alumin|\bal\b", names):
        return "aluminum", ""
    if re.search(r"copper core|copper-core", names):
        return "copper_core", ""
    if re.search(r"ro\d{4}|rogers", names):
        return "rogers", ""
    if re.search(r"ptfe|teflon|f4b|zyf", names):
        return "ptfe", ""
    if m := re.search(r"ceramic|polyolefin", names):
        return m[0], ""
    tg = ""
    if m := re.search(r"tg\s*-?\s*(\d{3})", names):
        tg = m[1]
    elif re.search(r"s1000-2|np-?175|it-?180|370hr", names):
        tg = "170"
    elif re.search(r"s1000h|np-?155|kb-?6165", names):
        tg = "155"
    return "fr4", tg


# =========================================================================== KiCad design

def _kv(node, key):
    return next((x for x in node[1:] if isinstance(x, list) and x and x[0] == key), None)


def _kvs(node, key):
    return [x for x in node[1:] if isinstance(x, list) and x and x[0] == key]


def _f(node, key, i=1, default=None):
    n = _kv(node, key)
    try:
        return float(n[i]) if n and len(n) > i else default
    except ValueError:
        return default


def _yes(v) -> bool | None:
    if v is None:
        return None
    return str(v).lower() in ("yes", "true", "1")


def _side_flags(node, key) -> tuple[bool | None, bool | None]:
    """(front, back) for KiCad 9/10 (tenting (front yes) (back no)) and KiCad 8 (tenting front back)."""
    n = _kv(node, key)
    if n is None:
        return None, None
    if len(n) > 1 and all(isinstance(x, str) for x in n[1:]):          # (tenting front back) / (tenting none)
        words = [x.lower() for x in n[1:]]
        return "front" in words, "back" in words
    fr = _kv(n, "front"); bk = _kv(n, "back")
    v = lambda x: None if x is None or len(x) < 2 or x[1] in ("none", "from_board") else _yes(x[1])
    return v(fr), v(bk)


def _xf(fx, fy, frot, px, py):
    a = math.radians(frot)
    return fx + px * math.cos(a) + py * math.sin(a), fy - px * math.sin(a) + py * math.cos(a)


def from_design(path: str | Path, rep: Report) -> None:
    root = _sexpr(Path(path).read_text(errors="replace"))
    pcb = root[0] if root and isinstance(root[0], list) else root
    src = "design"
    ver = pcb[1:] and _f(pcb, "version", default=0) or 0

    # ---- layers
    lays = _kv(pcb, "layers") or []
    cu = [l[1] for l in lays[1:] if isinstance(l, list) and len(l) > 1 and str(l[1]).endswith(".Cu")]
    if cu:
        rep.set("layers", len(cu), src, f"copper layers {', '.join(cu)}")

    # ---- stackup
    setup = _kv(pcb, "setup") or ["setup"]
    gen = _kv(pcb, "general") or ["general"]
    thick = _f(gen, "thickness")
    stack = _kv(setup, "stackup")
    materials = []
    if stack:
        cu_t = {}
        for l in _kvs(stack, "layer"):
            name = l[1]
            typ = (_kv(l, "type") or [None, ""])[1].lower()
            col = (_kv(l, "color") or [None, ""])[1]
            t = _f(l, "thickness")
            if typ == "copper" and t:
                cu_t[name] = t
            elif "solder mask" in typ and name.startswith("F.") and col:
                rep.set("color", _norm_color(col), src, f"F.Mask colour {col}")
            elif "silk screen" in typ and name.startswith("F.") and col:
                rep.set("silk_color", _norm_color(col), src, f"F.SilkS colour {col}")
            elif typ in ("core", "prepreg") or name.startswith("dielectric"):
                materials += [m for m in [(_kv(l, "material") or [None, ""])[1]] if m]
        outer = [cu_t[n] for n in ("F.Cu", "B.Cu") if n in cu_t]
        inner = [t for n, t in cu_t.items() if n not in ("F.Cu", "B.Cu")]
        if outer:
            rep.set("outer_copper_oz", _oz(max(outer)), src, f"outer copper {max(outer)} mm")
        if inner:
            rep.set("inner_copper_oz", _oz(max(inner)), src, f"inner copper {max(inner)} mm")
        fin = (_kv(stack, "copper_finish") or [None, ""])[1]
        _set_finish(rep, fin, src)
        if _yes((_kv(stack, "dielectric_constraints") or [None, "no"])[1]):
            rep.set("impedance", True, src, "stackup has impedance constraints")
        ec = (_kv(stack, "edge_connector") or [None, ""])[1]
        if ec in ("yes", "bevelled"):
            rep.set("gold_fingers", True, src, f"stackup: edge connector ({ec})")
            if ec == "bevelled":
                rep.set("gold_fingers_bevel", True, src, "edge connector bevelled")
        if _yes((_kv(stack, "castellated_pads") or [None, "no"])[1]):
            rep.set("castellated", True, src, "stackup: castellated pads")
        if _yes((_kv(stack, "edge_plating") or [None, "no"])[1]):
            rep.set("edge_plating", True, src, "stackup: plated board edge")
    if thick:
        rep.set("thickness", round(thick, 2), src, "board thickness")
    if materials:
        base, tg = _base_material(materials)
        rep.facts["dielectrics"] = sorted(set(materials))
        rep.set("base_material", base, src, f"dielectric {', '.join(sorted(set(materials)))}")
        if tg:
            rep.set("material", f"tg{tg}", src, f"dielectric {', '.join(sorted(set(materials)))}")

    # ---- board defaults for via covering
    ten_f, ten_b = _side_flags(setup, "tenting")
    if ten_f is None:      # KiCad 6/7: vias on mask was a plot option
        ppp = _kv(setup, "pcbplotparams") or []
        vom = _kv(ppp, "viasonmask")
        ten_f = ten_b = not _yes(vom[1]) if vom else True
    cov_f, cov_b = _side_flags(setup, "covering")
    plug_f, plug_b = _side_flags(setup, "plugging")
    board_fill = _yes((_kv(setup, "filling") or [None, None])[1])
    board_cap = _yes((_kv(setup, "capping") or [None, None])[1])

    # ---- outline
    segs = []

    def add_edge(n, fx=0.0, fy=0.0, frot=0.0):
        layer = (_kv(n, "layer") or [None, ""])[1]
        if layer != "Edge.Cuts":
            return
        kind = n[0].split("_", 1)[1]
        P = lambda k: (lambda v: _xf(fx, fy, frot, float(v[1]), float(v[2])))(_kv(n, k)) if _kv(n, k) else None
        if kind == "line":
            a, b = P("start"), P("end")
            segs.append((*a, *b))
        elif kind == "rect":
            a, b = P("start"), P("end")
            pts = [a, (b[0], a[1]), b, (a[0], b[1]), a]
            segs.extend((*pts[i], *pts[i + 1]) for i in range(4))
        elif kind == "circle":
            c, e = P("center"), P("end")
            r = math.hypot(e[0] - c[0], e[1] - c[1])
            pts = [(c[0] + r * math.cos(k * math.pi / 32), c[1] + r * math.sin(k * math.pi / 32)) for k in range(65)]
            segs.extend((*pts[i], *pts[i + 1]) for i in range(64))
        elif kind == "arc":
            a, m, b = P("start"), P("mid"), P("end")
            if m is None:     # KiCad 5/6 arcs: (start centre) (end point) (angle)
                c = P("start"); e = P("end"); ang = _f(n, "angle", default=90)
                r = math.hypot(e[0] - c[0], e[1] - c[1]); a0 = math.atan2(e[1] - c[1], e[0] - c[0])
                pts = G.arc(*c, r, a0, a0 + math.radians(ang))
            else:
                pts = _arc3(a, m, b)
            segs.extend((*pts[i], *pts[i + 1]) for i in range(len(pts) - 1))
        elif kind in ("poly", "curve"):
            pts = []
            for p in (_kv(n, "pts") or [])[1:]:
                if p[0] == "xy":
                    pts.append((float(p[1]), float(p[2])))
                elif p[0] == "arc":
                    pts += _arc3(*((float(q[1]), float(q[2])) for q in (_kv(p, k) for k in ("start", "mid", "end"))))
            if kind == "curve" and len(pts) == 4:       # cubic Bezier: the board doesn't reach its control points
                pts = [tuple((1-t)**3 * a + 3*t*(1-t)**2 * b + 3*t*t*(1-t) * c + t**3 * d for a, b, c, d in zip(*pts))
                       for t in (k / 32 for k in range(33))]
            pts = [_xf(fx, fy, frot, *q) for q in pts]
            if kind == "poly" and pts:
                pts.append(pts[0])
            segs.extend((*pts[i], *pts[i + 1]) for i in range(len(pts) - 1))

    for n in pcb[1:]:
        if isinstance(n, list) and n and isinstance(n[0], str) and n[0].startswith("gr_"):
            add_edge(n)

    # ---- footprints and pads
    pads = []            # dicts
    for fp in pcb[1:]:
        if not (isinstance(fp, list) and fp and fp[0] in ("footprint", "module")):
            continue
        at = _kv(fp, "at") or ["at", 0, 0]
        fx, fy = float(at[1]), float(at[2])
        frot = float(at[3]) if len(at) > 3 else 0.0
        ref = ""
        for node in fp[1:]:
            if not isinstance(node, list) or not node:
                continue
            if node[0] == "property" and len(node) > 2 and node[1] == "Reference":
                ref = node[2]
            elif node[0] == "fp_text" and len(node) > 2 and node[1] == "reference":
                ref = node[2]
            elif isinstance(node[0], str) and node[0].startswith("fp_"):
                add_edge(node, fx, fy, frot)
        for node in fp[1:]:
            if not (isinstance(node, list) and node and node[0] == "pad" and len(node) > 3):
                continue
            pat = _kv(node, "at") or ["at", 0, 0]
            px, py = _xf(fx, fy, frot, float(pat[1]), float(pat[2]))
            prot = float(pat[3]) if len(pat) > 3 else 0.0       # the board's angle; KiCad leaves out a 0
            size = _kv(node, "size") or ["size", 0, 0]
            drill = _kv(node, "drill")
            dval = 0.0
            if drill:
                nums = [x for x in drill[1:] if isinstance(x, str) and re.fullmatch(r"[\d.]+", x)]
                dval = float(nums[0]) if nums else 0.0
            layers = (_kv(node, "layers") or ["layers"])[1:]
            props = [x[1] for x in _kvs(node, "property") if len(x) > 1]
            post = [x[1] for k in ("front_post_machining", "back_post_machining") for x in _kvs(node, k) if len(x) > 1]
            pads.append(dict(ref=ref, num=node[1], type=node[2], shape=node[3], x=px, y=py, rot=prot,
                             w=float(size[1]), h=float(size[2]) if len(size) > 2 else float(size[1]),
                             drill=dval, layers=layers, props=props, post=post,
                             post_angle=[_f(x, "angle") for k in ("front_post_machining", "back_post_machining") for x in _kvs(node, k)]))

    # ---- vias and tracks
    vias = []
    widths = []
    for n in pcb[1:]:
        if not (isinstance(n, list) and n):
            continue
        if n[0] == "via":
            kind = n[1] if len(n) > 1 and isinstance(n[1], str) and n[1] in ("blind", "micro", "buried", "through") else "through"
            at = _kv(n, "at")
            vf, vb = _side_flags(n, "tenting")
            cf, cb = _side_flags(n, "covering")
            pf, pb = _side_flags(n, "plugging")
            fill = _yes((_kv(n, "filling") or [None, None])[1])
            cap = _yes((_kv(n, "capping") or [None, None])[1])
            vl = (_kv(n, "layers") or ["layers"])[1:]
            vias.append(dict(x=float(at[1]), y=float(at[2]), size=_f(n, "size", default=0.6), drill=_f(n, "drill", default=0.3),
                             kind=kind, layers=vl,
                             tent_f=ten_f if vf is None else vf, tent_b=ten_b if vb is None else vb,
                             cover=(cf if cf is not None else cov_f) or (cb if cb is not None else cov_b),
                             plug=(pf if pf is not None else plug_f) or (pb if pb is not None else plug_b),
                             fill=board_fill if fill is None else fill, cap=board_cap if cap is None else cap,
                             backdrill=bool(_kv(n, "secondary_drill") or _kv(n, "tertiary_drill") or _kv(n, "backdrill"))))
        elif n[0] in ("segment", "arc"):
            w = _f(n, "width")
            if w:
                widths.append(w)

    out = _outline(segs)
    _common(rep, src, out, pads=pads, vias=vias, widths=widths, layers=len(cu) or 2)

    tracks = []
    for n in pcb[1:]:
        if not isinstance(n, list) or not n or n[0] not in ("segment", "arc"):
            continue
        side = (_kv(n, "layer") or ["", ""])[1]
        if side not in ("F.Cu", "B.Cu"):
            continue
        a, b, m = (_kv(n, k) for k in ("start", "end", "mid"))
        if a and b:
            pts = [(float(pt[1]), float(pt[2])) for pt in (a, m, b) if pt]
            tracks.append((side[0], _f(n, "width"), _arc3(*pts) if m else pts))
    _artwork(rep, out, pads, vias, tracks, False)

    # order-number placeholder text
    texts = [n[1] for n in pcb[1:] if isinstance(n, list) and n and n[0] == "gr_text" and len(n) > 1]
    if any(re.search(r"JLCJLCJLCJLC|WayWay", t, re.I) for t in texts):
        rep.facts["order_number_position"] = True


def _arc3(a, m, b):
    (x1, y1), (x2, y2), (x3, y3) = a, m, b
    d = 2 * (x1 * (y2 - y3) + x2 * (y3 - y1) + x3 * (y1 - y2))
    if abs(d) < 1e-12:
        return [a, b]
    ux = ((x1 ** 2 + y1 ** 2) * (y2 - y3) + (x2 ** 2 + y2 ** 2) * (y3 - y1) + (x3 ** 2 + y3 ** 2) * (y1 - y2)) / d
    uy = ((x1 ** 2 + y1 ** 2) * (x3 - x2) + (x2 ** 2 + y2 ** 2) * (x1 - x3) + (x3 ** 2 + y3 ** 2) * (x2 - x1)) / d
    r = math.hypot(x1 - ux, y1 - uy)
    a1, a2, a3 = (math.atan2(p[1] - uy, p[0] - ux) for p in (a, m, b))
    ccw = (a2 - a1) % (2 * math.pi) < (a3 - a1) % (2 * math.pi)
    span = (a3 - a1) % (2 * math.pi) if ccw else -((a1 - a3) % (2 * math.pi))
    return G.arc(ux, uy, r, a1, a1 + span)


def _covers(s: G.Shape, x, y) -> bool:
    """Copper of this flash or region at (x, y)? Its real shape: a ring's hole and a round pad's corners are bare."""
    if s.kind == "region":
        return _inside(x, y, s.pts)
    x, y, hit = x - s.x, y - s.y, False
    for on, pts, r in s.parts:
        if _seg_dist(x, y, *pts[0], *pts[-1]) <= r if r else _inside(x, y, pts):
            hit = on
    return hit


def _in_pad(x, y, p, grow=0.0) -> bool:
    if "copper" in p:            # from gerbers: the drill's centre and rim
        if abs(x - p["x"]) > p["w"] / 2 or abs(y - p["y"]) > p["h"] / 2:
            return False
        rim = [(-grow * math.cos(k * math.pi / 4), -grow * math.sin(k * math.pi / 4)) for k in range(8)]
        return all(_covers(p["copper"], x + dx, y + dy) for dx, dy in [(0, 0)] + rim)
    dx, dy = x - p["x"], y - p["y"]
    a = math.radians(p["rot"])
    lx = dx * math.cos(a) - dy * math.sin(a)
    ly = dx * math.sin(a) + dy * math.cos(a)
    if p["shape"] == "circle":
        return math.hypot(lx, ly) <= p["w"] / 2 + grow
    return abs(lx) <= p["w"] / 2 + grow and abs(ly) <= p["h"] / 2 + grow


def _artwork(rep, out, pads, vias, tracks, flip):
    """Numeric drawing primitives in board-local millimetres, with Y pointing down."""
    if not out.bbox or not out.loops:
        return
    left, low, right, high = out.bbox

    def xy(x, y):
        return [round(x - left, 4), round(high - y if flip else y - low, 4)]

    def path(points):
        return [xy(x, y) for x, y in points]

    lands, drills = [], []
    for pad in pads:
        pos = xy(pad["x"], pad["y"])
        if pad["drill"]:
            drills.append([*pos, pad["drill"]])
        if pad["type"] == "np_thru_hole":
            continue
        for side in ("F", "B"):
            if side + ".Cu" in pad["layers"] or "*.Cu" in pad["layers"]:
                lands.append([side, *pos, pad["w"], pad["h"], -pad["rot"], pad["shape"], pad["ref"]])
    rep.facts["artwork"] = dict(width=right-left, height=high-low,
        loops=[path(loop) for loop in out.loops], pads=lands, drills=drills,
        vias=[[*xy(v["x"], v["y"]), v["size"], v["drill"]] for v in vias],
        tracks=[[side, w, path(pts)] for side, w, pts in tracks])


def _common(rep: Report, src: str, out: Outline, *, pads, vias, widths, layers) -> None:
    """Shared detection over normalised pads / vias / outline (design or gerbers)."""
    bb = out.bbox
    if bb:
        w, h = bb[2] - bb[0], bb[3] - bb[1]
        rep.set("size", f"{round(w, 2):g}x{round(h, 2):g}", src, "board outline")
        rep.facts["outline_loops"] = len(out.loops)
        if len(out.boards) > 1:
            sizes = _sizes([(x1 - x0, y1 - y0) for x0, y0, x1, y1 in map(_bbox, out.boards)], 0.1)
            rep.facts["boards_in_file"] = len(out.boards)
            rep.set("designs", len(sizes), src, f"{len(out.boards)} separate board outlines, {len(sizes)} different")
            # jlcpcb.com/help/article/different-design-in-your-pcb-files
            rep.warnings.append(f"{len(out.boards)} separate boards in one file: JLC charges this as "
                                f"{'a panel' if len(sizes) == 1 else f'{len(sizes)} designs'} if tabs or V-cuts join them, "
                                f"else as {len(out.boards)} designs, even if they are identical; set pcb.panel / pcb.designs")
    elif not bb:
        rep.warnings.append("no board outline found (Edge.Cuts / profile layer); size not detected, set pcb.size")
    # a customer panel: one outline holding several boards held by tabs with mouse bites
    bites = [(p["x"], p["y"], p["drill"] / 2) for p in pads if p["type"] == "np_thru_hole" and 0.3 <= p["drill"] <= 1.0]
    if bb and len(out.boards) == 1 and (len(bites) >= 6 or len(out.loops) > 1):
        pieces = _panel_pieces(out, bites)
        total = sum(p[2] for p in pieces) or 1
        pieces = [p for p in pieces if min(p[0], p[1]) > 3]        # no crumbs from between the mouse bites
        joints = [(p["x"], p["y"]) for p in pads if p["type"] == "thru_hole" or any("Paste" in l for l in p["layers"])]
        joints += [(v["x"], v["y"]) for v in vias]

        def holds(p, x, y) -> bool:
            return p[3] <= x <= p[3] + p[0] and p[4] <= y <= p[4] + p[1]

        def is_frame(p) -> bool:
            """A piece around others with no joints of its own (an L-shaped board can be around one too)."""
            inner = [q for q in pieces if q is not p and holds(p, q[3], q[4]) and holds(p, q[3] + q[0], q[4] + q[1])]
            return bool(inner) and p[2] < 0.8 * p[0] * p[1] and not any(
                holds(p, *xy) and not any(holds(q, *xy) for q in inner) for xy in joints)

        # strips up to 10 mm wide are rails; if there are only strips, those with joints are the boards
        found = [p for p in pieces if not is_frame(p)]
        boards = [p for p in found if min(p[0], p[1]) > 10] or [p for p in found if any(holds(p, *xy) for xy in joints)]
        rails = [p for p in pieces if p not in boards and p[2] > 0.01 * total]
        if not boards and len(found) > 1:
            rep.warnings.append(f"{len(found)} pieces up to 10 mm wide joined by tabs, without paste, plated holes or vias: "
                                "taken for rails. If they are boards, set pcb.panel = \"customer\", pcb.panel_x and pcb.panel_y")
        if len(boards) >= 2:
            kinds = _sizes([p[:2] for p in boards], 2.5)      # tab stubs change a side by up to 2.5 mm
            rep.facts["panel_boards"] = [(round(p[0], 1), round(p[1], 1)) for p in boards]
            rep.set("panel", "customer", src, f"{len(boards)} boards joined by tabs/mouse bites"
                                              + (f", {len(rails)} rails/frame pieces" if rails else ""))
            rep.set("panel_boards", len(boards), src, ", ".join(f"{w:.1f}x{h:.1f}" for w, h, *_ in boards))
            if len(kinds) > 1:
                rep.set("designs", len(kinds), src, f"{len(kinds)} different board sizes in the panel (more than 2.5 mm apart): "
                                                    + ", ".join(f"{a:.1f}x{b:.1f}" for a, b in kinds))

    # ---- vias
    through = [v for v in vias if v["kind"] == "through"]
    hdi = [v for v in vias if v["kind"] in ("blind", "buried", "micro")]
    if vias:
        rep.facts.update(vias=len(vias), min_via_hole=min(v["drill"] for v in vias), min_via_dia=min(v["size"] for v in vias))
    # small plated holes in footprints count too (thermal vias of a QFN)
    small = [(p["drill"], min(p["w"], p["h"])) for p in pads if p["type"] == "thru_hole" and 0 < p["drill"] < 0.295]
    plated = [(v["drill"], v["size"]) for v in through or vias] + small
    if plated:
        mh, md = min(d for d, _ in plated), min(s for _, s in plated)
        rep.set("min_via", _via_tier(mh, md, layers), src, f"{len(vias)} vias" + (f" and {len(small)} small pad holes" if small else "")
                + f", smallest hole {mh:g} mm, smallest pad {md:g} mm")
    if hdi:
        kinds = sorted({v["kind"] for v in hdi})
        rep.set("base_material", "hdi", src, f"{len(hdi)} {'/'.join(kinds)} vias", force=True)
        rep.warnings.append(f"{len(hdi)} {'/'.join(kinds)} vias: JLC builds these as HDI (separate quote); "
                            "not priced here")
    if any(v["backdrill"] for v in vias):
        rep.set("backdrill", True, src, f"{sum(v['backdrill'] for v in vias)} backdrilled vias")

    # via in pad: a via inside an SMD pad (copper pad with paste, or any smd pad)
    smd = [p for p in pads if p["type"] in ("smd", "connect") and any(l.endswith(".Cu") for l in p["layers"])]
    vip = []
    if smd and vias:
        grid = defaultdict(list)
        for p in smd:
            r = max(p["w"], p["h"]) / 2
            for gx in range(int((p["x"] - r) // 2), int((p["x"] + r) // 2) + 1):
                for gy in range(int((p["y"] - r) // 2), int((p["y"] + r) // 2) + 1):
                    grid[(gx, gy)].append(p)
        for v in vias:
            for p in grid.get((int(v["x"] // 2), int(v["y"] // 2)), []):
                if _in_pad(v["x"], v["y"], p, grow=-v["drill"] / 2 + 0.01):
                    vip.append((v, p))
                    break
    rep.facts["via_in_pad"] = len(vip)

    # via covering
    if vias:
        filled = [v for v in vias if v.get("fill") or v.get("cap")]
        plugged = [v for v in vias if v.get("plug") or v.get("cover")]
        vip_ids = {id(v) for v, _ in vip}
        open_ = [v for v in vias if id(v) not in vip_ids and (v.get("tent_f") is False or v.get("tent_b") is False)]
        if vip:
            refs = sorted({p["ref"] for _, p in vip if p.get("ref")})
            where = f" ({', '.join(refs[:6])}{'...' if len(refs) > 6 else ''})" if refs else ""
            rep.set("via_in_pad", len(vip), src, f"{len(vip)} vias inside SMD pads{where}")
        if filled:
            rep.set("via_covering", "epoxy_filled", src, f"{len(filled)} vias marked filled/capped")
        elif plugged:
            rep.set("via_covering", "plugged", src, f"{len(plugged)} vias marked plugged/covered")
        elif open_ and len(open_) >= 0.5 * len(vias):
            rep.set("via_covering", "untented", src, f"{len(open_)} of {len(vias)} vias have mask openings")
        else:
            note = f"all {len(vias)} vias covered by solder mask" if not open_ else \
                f"{len(vias) - len(open_)} of {len(vias)} vias covered ({len(open_)} open: test points?)"
            rep.set("via_covering", "tented", src, note)
        if vip and not filled and "via_in_pad_warned" not in rep.facts:
            rep.facts["via_in_pad_warned"] = True
            rep.warnings.append(f"{len(vip)} vias sit inside SMD pads and aren't marked filled: fine for thermal "
                                f"vias, but solder can wick down them. For flat pads (BGA, fine pitch) order "
                                f"pcb.via_covering = \"epoxy_filled\" (JLC's via-in-pad / POFV; free on 6+ layers)")

    # ---- holes and pads
    pth = [p for p in pads if p["type"] == "thru_hole" and p["drill"]]
    if pth:
        rep.facts["min_pth"] = min(p["drill"] for p in pth)
    holes = [v["drill"] for v in vias] + [p["drill"] for p in pads if p["drill"]]
    if holes:
        rep.set("min_hole_mm", round(min(holes), 3), src, f"smallest drilled hole {min(holes):g} mm")
        big = max(holes)
        if big > 6.3:
            rep.warnings.append(f"a {big:g} mm hole: JLC drills up to 6.3 mm; bigger holes are milled (check)")
    if widths:
        rep.set("min_trace_mm", round(min(widths), 3), src, f"thinnest track {min(widths):g} mm")

    cast = [p for p in pads if "pad_prop_castellated" in p["props"]]
    if not cast and out.segs:
        cast = [p for p in pth if (out.near_edge(p["x"], p["y"]) or p["drill"] > 3.5)
                and out.dist(p["x"], p["y"]) < p["drill"] / 2 - 0.05]
    if cast:
        refs = sorted({p["ref"] for p in cast if p["ref"]})
        rep.set("castellated", True, src, f"{len(cast)} plated holes cut by the board edge"
                                          + (f" ({', '.join(refs[:4])})" if refs else ""))
    pf = [p for p in pads if "pad_prop_pressfit" in p["props"]]
    if pf:
        rep.set("press_fit", True, src, f"{len(pf)} press-fit holes")
    cs = [(p, a) for p in pads for k, a in zip(p["post"], p["post_angle"]) if k == "countersink"]
    if cs:
        ang = sorted({round(a or 90) for _, a in cs})
        rep.set("countersink", ang[0], src, f"{len(cs)} countersunk holes ({', '.join(f'{a}°' for a in ang)})")
    if any(k == "counterbore" for p in pads for k in p["post"]):
        rep.warnings.append("counterbored holes: not on JLC's standard form (ask JLC)")

    # gold fingers: SMD pads without paste that reach the board edge, 3+ in a row
    if out.segs and "gold_fingers" not in rep.spec:
        cand = [p for p in smd if not any("Paste" in l for l in p["layers"])
                and _finger(p["w"], p["h"]) and _edge_reach(p, out) < 0.3]
        rows = defaultdict(list)
        for p in cand:
            rows[(p["ref"], round(p["y"] if p["w"] < p["h"] else p["x"], 0))].append(p)
        fingers = [r for r in rows.values() if len(r) >= 3]
        if fingers:
            rep.set("gold_fingers", True, src, f"{sum(len(r) for r in fingers)} edge-connector pads at the board edge")


def _finger(w: float, h: float) -> bool:
    """Shaped like an edge connector's contact."""
    return min(w, h) < 5 and max(w, h) >= 1.5 * min(w, h)


def _edge_reach(p, out: Outline) -> float:
    """Distance from the pad's far end to the board edge."""
    a = math.radians(p["rot"])
    best = 1e9
    for sx, sy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        lx, ly = sx * p["w"] / 2, sy * p["h"] / 2
        x = p["x"] + lx * math.cos(a) + ly * math.sin(a)
        y = p["y"] - lx * math.sin(a) + ly * math.cos(a)
        best = min(best, out.dist(x, y))
    return best


# =========================================================================== job file

def from_job(data: dict, rep: Report) -> None:
    src = "job file"
    g = data.get("GeneralSpecs", {})
    if g.get("LayerNumber"):
        rep.set("layers", int(g["LayerNumber"]), src)
    if g.get("BoardThickness"):
        rep.set("thickness", float(g["BoardThickness"]), src)
    _set_finish(rep, g.get("Finish") or "", src)
    for k, key in (("ImpedanceControlled", "impedance"), ("Castellated", "castellated"),
                   ("EdgePlating", "edge_plating"), ("EdgeConnector", "gold_fingers"),
                   ("EdgeConnectorBevelled", "gold_fingers_bevel"), ("Press-fit", "press_fit")):
        if g.get(k):
            rep.set(key, True, src, k)
    copper = [m for m in data.get("MaterialStackup", []) if m.get("Type") == "Copper"]      # from top to bottom
    for m in data.get("MaterialStackup", []):
        t, col = m.get("Type", ""), m.get("Color", "")
        if t == "SolderMask" and col and "top" in m.get("Name", "").lower():
            rep.set("color", _norm_color(col), src, f"solder mask {col}")
        if t == "Legend" and col and "top" in m.get("Name", "").lower():
            rep.set("silk_color", _norm_color(col), src, f"legend {col}")
        if t == "Copper" and m.get("Thickness"):
            key = "outer_copper_oz" if m is copper[0] or m is copper[-1] else "inner_copper_oz"
            rep.set(key, _oz(float(m["Thickness"])), src, f"{m.get('Name')} {m['Thickness']} mm")
        if t == "Dielectric" and m.get("Material"):
            base, tg = _base_material([m["Material"]])
            rep.set("base_material", base, src, f"dielectric {m['Material']}")
            if tg:
                rep.set("material", f"tg{tg}", src, f"dielectric {m['Material']}")


# =========================================================================== gerbers

def _pick_outline(layers: list[G.Layer], rep: Report) -> Outline:
    """The outline file JLC goes by: one with a complete outline, and of several the lowest .GM number, then .GM, then
    .GKO and others (jlcpcb.com/help/article/instructions-for-ordering, 12). An X2 profile says that it is the one.
    Complete is one closed line around most of the copper: layers with part bodies have closed lines too. If no file
    has that, the largest one is used."""
    copper = [(s.x, s.y) for l in layers if l.role == "copper" for s in l.shapes]
    copper = copper[::len(copper) // 100 + 1]

    def rank(found):
        l, out = found
        m = re.search(r"\.gm(\d*)$", l.name.lower())
        x0, y0, x1, y1 = out.bbox
        complete = len(out.boards) == 1 and sum(_inside(*xy, out.boards[0]) for xy in copper) >= len(copper) / 2
        return (not l.attrs.get("FileFunction", "").startswith("Profile"), not complete,
                (int(m[1] or 98) if m else 99) if complete else -(x1 - x0) * (y1 - y0))

    found = [(l, _outline([s for sh in l.shapes for s in _shape_segs(sh)])) for l in layers if l.role == "outline"]
    found = sorted((f for f in found if f[1].segs), key=rank)
    if not found:
        return _outline([])
    names = [f"{l.name} ({o.bbox[2] - o.bbox[0]:.4g}x{o.bbox[3] - o.bbox[1]:.4g} mm)" for l, o in found]
    out = found[0][1]
    other = [n for n, (_, o) in zip(names, found) if any(abs(a - b) > 0.1 for a, b in zip(o.bbox, out.bbox))]
    if other:
        rep.warnings.append(f"board outline read from {names[0]}, ignoring {', '.join(other)}. If that is the wrong file, "
                            "take it out of the gerbers or set pcb.size")
    return out


def from_gerbers(path: str | Path, rep: Report) -> None:
    src = "gerbers"
    layers = G.load(path)
    empty = {l.name for l in layers if l.role == "drill" and not l.holes}
    # job file inside the set
    for name, text in G._read_files(path):
        if name.lower().endswith(".gbrjob"):
            try:
                from_job(json.loads(text), rep)
            except ValueError:
                pass
        elif name in empty and re.search(r"^\s*X[-+\d]", text, re.M):
            rep.warnings.append(f"{name}: no tool sizes found, so its holes are not counted. Export the drill file "
                                "with a tool list in its header, or set pcb.min_via")
    cu = sorted([l for l in layers if l.role == "copper"], key=lambda l: l.index)
    n_cu = len(cu)
    if n_cu:
        rep.set("layers", n_cu, src, f"{n_cu} copper layer files")
    elif "layers" not in rep.spec:
        rep.warnings.append("no copper layer recognised by its file name or X2 attributes: set pcb.layers")
    soft = next((l.software for l in layers if l.software), "")
    rep.facts["software"] = soft
    out = _pick_outline(layers, rep)

    top = next((l for l in cu if l.index == 1), None)
    bot = next((l for l in cu if l.index == n_cu and n_cu > 1), None)
    masks = {l.side: l for l in layers if l.role == "mask"}
    pastes = {l.side: l for l in layers if l.role == "paste"}
    drills = [l for l in layers if l.role == "drill"]
    holes = [h for l in drills for h in l.holes]
    if not drills and n_cu > 1 and "min_via" not in rep.spec:
        rep.warnings.append("No drill file found. Via dimensions and via-in-pad counts are unverified.")

    # blind / buried / backdrill files
    def drill_kind(l: G.Layer) -> str:
        n = l.name.lower()
        if "backdrill" in n or any("backdrill" in h.func.lower() for h in l.holes):
            return "backdrill"
        ff = l.attrs.get("FileFunction", "").lower()
        if re.search(r"blind|buried", ff or n) or (not ff and re.search(r"front-in\d|in\d+-back|in\d+-in\d+", n)):
            return "partial"
        # drilled layers from the attribute, else from a name like board-1-2.drl (board-2025-12.drl is a date)
        span = re.match(r"\w+,(\d+),(\d+)", ff) or re.search(r"[-_]l?(\d+)[-_]l?(\d+)\.(?:drl|txt|xln)$", n)
        a, b = (int(span[1]), int(span[2])) if span else (1, n_cu)
        return "partial" if 1 <= a < b <= n_cu and (a, b) != (1, n_cu) else "through"

    for l in drills:
        k = drill_kind(l)
        if k == "backdrill" and l.holes:
            rep.set("backdrill", True, src, f"backdrill file {l.name}")
        elif k == "partial" and l.holes:
            rep.set("base_material", "hdi", src, f"blind/buried drill file {l.name}", force=True)
            rep.warnings.append(f"{l.name}: blind/buried vias; JLC builds these as HDI (separate quote), not priced here")

    through_holes = [h for l in drills if drill_kind(l) == "through" for h in l.holes]

    # copper pads per outer layer, indexed on a grid
    def index(shapes):
        grid = defaultdict(list)
        for s in shapes:
            if s.kind in ("flash", "region") and s.dark:
                x0, y0, x1, y1 = s.bbox()
                for gx in range(int(x0 // 2), int(x1 // 2) + 1):
                    for gy in range(int(y0 // 2), int(y1 // 2) + 1):
                        grid[(gx, gy)].append(s)
        return grid

    def at(grid, x, y, grow=0.0, pred=None):
        for s in grid.get((int(x // 2), int(y // 2)), []):
            if pred and not pred(s):
                continue
            if s.kind == "region" and s.pts:
                if _inside(x, y, s.pts):
                    return s
                continue
            x0, y0, x1, y1 = s.bbox()
            if x0 - grow <= x <= x1 + grow and y0 - grow <= y <= y1 + grow:
                return s
        return None

    gtop = index(top.shapes) if top else {}
    gbot = index(bot.shapes) if bot else {}
    gmask = {k: index(v.shapes) for k, v in masks.items()}
    gpaste = {k: index(v.shapes) for k, v in pastes.items()}

    # vias: X2 ViaDrill, else small plated holes with a small copper ring and no paste
    def around(h: G.Hole) -> list[G.Shape]:
        """The copper flashed at the hole; a drill file in inches is up to a few microns off."""
        return [s for grid in (gtop, gbot) for s in grid.get((int(h.x // 2), int(h.y // 2)), [])
                if s.kind == "flash" and abs(s.x0 - h.x) < 0.02 and abs(s.y0 - h.y) < 0.02]

    def ring_at(h: G.Hole):
        """The smallest copper flash around the hole (its pad or via ring)."""
        return min((s for s in around(h) if s.w >= h.d), key=lambda s: s.w, default=None)

    def is_via(h: G.Hole) -> bool:
        if not h.plated or h.slot:
            return False
        if h.func:
            return "via" in h.func.lower()
        ring = ring_at(h)
        if ring is not None and ring.func:
            return "via" in ring.func.lower()
        # no attributes: a small hole with a thin ring (or none: inside a pad or a pour)
        return h.d <= 0.5 and (ring is None or ring.w <= h.d + 0.6)

    vias, pads = [], []
    for h in through_holes:
        if is_via(h):
            ring = ring_at(h)
            size = ring.w if ring is not None and ring.w <= h.d + 0.6 else h.d + 0.3
            # a mask opening made for this via (not a bigger pad opening it happens to sit in)
            own = lambda m: m is not None and max(m.w, m.h) <= size + 0.4
            mf = at(gmask.get("top", {}), h.x, h.y) if "top" in gmask else None
            mb = at(gmask.get("bottom", {}), h.x, h.y) if "bottom" in gmask else None
            mf = mf if own(mf) else None
            mb = mb if own(mb) else None
            vias.append(dict(x=h.x, y=h.y, drill=h.d, size=size, kind="through", layers=[],
                             tent_f=mf is None, tent_b=mb is None, backdrill=False))
        elif h.plated:
            cast = "castel" in h.func.lower()
            pf = "pressfit" in h.func.lower().replace("-", "")
            ring = ring_at(h)
            w = min(ring.w, ring.h) if ring is not None else h.d + 0.3
            pads.append(dict(ref="", num="", type="thru_hole", shape="circle", x=h.x, y=h.y, rot=0, w=w, h=w,
                             drill=h.d, layers=["*.Cu"],
                             props=(["pad_prop_castellated"] if cast else []) + (["pad_prop_pressfit"] if pf else []),
                             post=[], post_angle=[]))
        else:
            pads.append(dict(ref="", num="", type="np_thru_hole", shape="circle", x=h.x, y=h.y, rot=0, w=h.d, h=h.d,
                             drill=h.d, layers=[], props=[], post=[], post_angle=[]))

    # SMD pads: copper flashes/regions that have paste (or are marked SMDPad), per outer side;
    # not the rings of drilled holes
    drilled = {id(s): h.d for h in through_holes for s in around(h)}
    for side, lay, grid_p in (("top", top, gpaste.get("top")), ("bottom", bot, gpaste.get("bottom"))):
        if not lay:
            continue
        for s in lay.shapes:
            if not s.dark or s.kind not in ("flash", "region"):
                continue
            hd = drilled.get(id(s))
            if hd is not None and max(s.w, s.h) <= hd + 0.6:
                continue          # a via ring
            fn = s.func.lower()
            if "via" in fn or "componentpad" in fn or "castellat" in fn or "conductor" in fn or "fiducial" in fn:
                continue
            if not fn and s.kind == "region" and side in gmask and not any(
                    max(m.w, m.h) >= 0.8 * max(s.w, s.h) for m in gmask[side].get((int(s.x // 2), int(s.y // 2)), [])):
                continue          # a pour: solder mask covers most of it
            x0, y0, x1, y1 = s.bbox()
            has_paste = bool(grid_p) and any(x0 <= q.x <= x1 and y0 <= q.y <= y1
                                             for q in grid_p.get((int(s.x // 2), int(s.y // 2)), []))
            smd_fn = re.search(r"smdpad|bgapad|connectorpad|heatsinkpad|testpad", fn)
            if smd_fn or has_paste or (not fn and (s.kind == "flash" or _finger(s.w, s.h))):
                # no paste and no X2 function: an SMD pad only if the mask opens over it
                if not (smd_fn or has_paste):
                    if not (side in gmask and at(gmask[side], s.x, s.y)):
                        continue
                lname = "F" if side == "top" else "B"
                pads.append(dict(ref=s.ref, num=s.pin or "", type="smd", shape="circle" if s.ap == "C" else "rect",
                                 x=s.x, y=s.y, rot=0,
                                 w=s.w, h=s.h, drill=0.0, copper=s,
                                 layers=[f"{lname}.Cu", f"{lname}.Mask"] + ([f"{lname}.Paste"] if has_paste else []),
                                 props=[], post=[], post_angle=[]))

    # thinnest conductor
    widths = [s.w for l in cu for s in l.shapes if s.kind in ("draw", "arc") and s.dark and s.w > 0.01
              and (not s.func or s.func.lower().startswith("conductor"))]
    _common(rep, src, out, pads=pads, vias=vias, widths=widths, layers=n_cu or 2)

    if "artwork" not in rep.facts:
        tracks = [(side, s.w, s.pts or [(s.x0, s.y0), (s.x, s.y)])
                  for side, layer in (("F", top), ("B", bot)) if layer
                  for s in layer.shapes if s.kind in ("draw", "arc") and s.dark]
        _artwork(rep, out, pads, vias, tracks, True)

    # copper over the board edge (edge plating), apart from castellated holes and gold fingers
    if out.loops and (top or bot):
        cast_xy = [(p["x"], p["y"], p["drill"]) for p in pads if "pad_prop_castellated" in p["props"]
                   or (p["type"] == "thru_hole" and out.near_edge(p["x"], p["y"]) and out.dist(p["x"], p["y"]) < p["drill"] / 2)]
        over = 0.0
        for lay in (top, bot):
            if not lay:
                continue
            for s in lay.shapes:
                if not s.dark or s.kind not in ("region", "flash"):
                    continue
                if any(math.hypot(s.x - cx, s.y - cy) < d + 0.5 for cx, cy, d in cast_xy):
                    continue
                if s.kind == "region" and s.pts:
                    pts = s.pts                      # the pour's own outline, not its bbox
                else:                                # a flash: the middles of its sides
                    pts = [(s.x - s.w / 2, s.y), (s.x + s.w / 2, s.y), (s.x, s.y - s.h / 2), (s.x, s.y + s.h / 2)]
                bx0, by0, bx1, by1 = s.bbox()
                ob = out.bbox
                if bx0 > ob[0] + 3 and by0 > ob[1] + 3 and bx1 < ob[2] - 3 and by1 < ob[3] - 3 and \
                        not any(out._index().get((gx, gy)) for gx in range(int(bx0 // 2), int(bx1 // 2) + 1)
                                for gy in range(int(by0 // 2), int(by1 // 2) + 1)):
                    continue                         # nowhere near an edge
                outside = []
                for c in pts:
                    if out.near_edge(*c):
                        d = out.dist(*c)
                    elif ob[0] <= c[0] <= ob[2] and ob[1] <= c[1] <= ob[3]:
                        continue                     # well inside the outline's box, away from edges
                    else:
                        d = 9.0
                    if d > 0.05 and (d < 2 and not out.inside(*c) or not (ob[0] <= c[0] <= ob[2] and ob[1] <= c[1] <= ob[3])):
                        outside.append(c)
                if len(outside) >= 2 and (out.inside(s.x, s.y) or any(out.inside(*c) for c in pts)):   # it crosses the edge
                    xs = [c[0] for c in outside]; ys = [c[1] for c in outside]
                    length = max(max(xs) - min(xs), max(ys) - min(ys))
                    if not (_finger(s.w, s.h) and length < min(s.w, s.h) + 0.05):      # a gold finger's end
                        over += max(length, 0.5)
        if over > 2:
            rep.set("edge_plating", True, src, f"copper reaches past the board edge ({over:.0f} mm)")

    rep.facts["holes"] = len(holes)


# =========================================================================== entry point

def detect(paths: list[str | Path]) -> Report:
    rep = Report()
    paths = [Path(p) for p in paths]
    for p in sorted(paths, key=lambda p: 0 if p.suffix == ".kicad_pcb" else 1 if p.suffix == ".gbrjob" else 2):
        if p.suffix == ".kicad_pcb":
            from_design(p, rep)
        elif p.suffix == ".gbrjob":
            from_job(json.loads(p.read_text()), rep)
        else:
            from_gerbers(p, rep)
    # JLC defaults for anything not found
    defaults = dict(base_material="fr4", thickness=1.6, color="green", silk_color="white", finish="hasl_leaded",
                    outer_copper_oz=1, via_covering="tented", min_via="0.3/0.4")
    finish = rep.facts.get("finish_unset")
    if finish:
        rep.warnings.append(f"no price for the design's finish '{finish}': quoted with "
                            f"{rep.spec.get('finish', 'a default finish')}; set pcb.finish")
    for k, v in defaults.items():
        if k not in rep.spec:
            rep.set(k, v, "default", f"no price for '{finish}': JLC's default" if k == "finish" and finish else
                    "not in the files: JLC's default")
    thick = float(rep.spec["thickness"])
    if rep.spec["base_material"] == "fr4" and abs(_thickness(thick) - thick) > 0.105:
        rep.warnings.append(f"{thick:g} mm board: quoted as {_thickness(thick):g} mm, the nearest thickness with a price; "
                            "set pcb.thickness")
    if rep.spec.get("layers", 2) >= 4:
        if "inner_copper_oz" not in rep.spec:
            rep.set("inner_copper_oz", 0.5, "default", "not in the files: JLC's default")
        tier = rep.spec.get("min_via", "")
        if tier == "0.3/0.4":
            rep.spec["min_via"] = "0.3/0.45"
    if rep.spec.get("finish") == "hasl_leaded" and rep.spec.get("thickness", 1.6) < 0.8 and rep.spec.get("layers", 2) <= 2:
        rep.warnings.append("JLC doesn't offer leaded HASL on 0.4/0.6 mm 2-layer boards; pick another finish")
    if rep.spec.get("base_material", "fr4") not in ("fr4",):
        rep.warnings.append(f"base material {rep.spec['base_material']}: JLC prices this on a different form; "
                            "the quote below is for FR-4")
    rep.warnings = list(dict.fromkeys(rep.warnings))      # a design and its gerbers can give the same one
    rep.choices = [
        "board outline tolerance (±0.2 mm regular, ±0.1 mm precision)",
        "material brand / TG (FR4 TG135 unless the stackup names one)",
        "mark on PCB (order number, remove mark, 2D barcode)",
        "UL marking, product type, appearance quality, silkscreen technology",
        "packaging (box, paper between boards, humidity card), inspection reports, 4-wire Kelvin test",
        "build time, confirm production file",
    ]
    if rep.facts.get("order_number_position"):
        rep.findings.append(Finding("order_number", "specified position", "design", "'JLCJLCJLCJLC' text on silkscreen"))
    return rep


def pcb_fields(rep: Report) -> dict:
    """The report as PcbSpec fields (the `[pcb]` keys of a job file)."""
    from dataclasses import fields as _fields
    from .model import PcbSpec
    names = {f.name for f in _fields(PcbSpec)} | {"size"}
    out = {k: v for k, v in rep.spec.items() if k in names}
    if rep.spec.get("panel") == "customer" and rep.spec.get("panel_boards"):
        out["panel_x"], out["panel_y"] = int(rep.spec["panel_boards"]), 1
    if "countersink" in out and out["countersink"]:
        out["countersink"] = int(out["countersink"])
    if "thickness" in out:
        out["thickness"] = _thickness(float(out["thickness"]))
    if "min_via" in out:
        out["min_via"] = str(out["min_via"]).split("/")[0]
    return out
