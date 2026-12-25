"""A small Gerber (RS-274X, X2) and Excellon reader: enough geometry to detect fab features.

Reads a zip or folder of fabrication files and classifies each file (copper layer, mask, paste,
legend, outline, drill), using X2 file attributes when present, then KiCad, Altium/Protel,
EasyEDA and Eagle file names. Every flash, draw and region keeps its aperture size and its X2
object/aperture attributes (pad vs via, component, net).
"""

from __future__ import annotations

import math
import re
import zipfile
import zlib
from dataclasses import dataclass, field, replace
from pathlib import Path


@dataclass
class Shape:
    kind: str                     # flash | draw | arc | region
    x: float                      # flash: centre; draw/arc: end; region: centre of bbox
    y: float
    w: float = 0.0                # flash: aperture width (bbox); draw: line width
    h: float = 0.0
    x0: float = 0.0               # draw/arc: start; flash: its point, which a macro needn't be centred on
    y0: float = 0.0
    pts: list[tuple[float, float]] | None = None   # region outline / arc samples
    func: str = ""                # X2 aperture function (SMDPad, ViaPad, Conductor, ...)
    ap: str = ""                  # aperture template: C, R, O, P or a macro name
    ref: str = ""                 # X2 component (TO.C or TO.P)
    pin: str | None = None        # X2 pad number (TO.P); None: not a component's pad
    net: str = ""
    dark: bool = True             # polarity (LPD / LPC)
    parts: list | None = None     # flash: the aperture's real shape, see _aperture

    def bbox(self) -> tuple[float, float, float, float]:
        if self.kind == "flash":
            return self.x - self.w / 2, self.y - self.h / 2, self.x + self.w / 2, self.y + self.h / 2
        if self.kind == "region" and self.pts:
            xs = [p[0] for p in self.pts]; ys = [p[1] for p in self.pts]
            return min(xs), min(ys), max(xs), max(ys)
        pts = self.pts or [(self.x0, self.y0), (self.x, self.y)]
        xs = [p[0] for p in pts]; ys = [p[1] for p in pts]
        r = self.w / 2
        return min(xs) - r, min(ys) - r, max(xs) + r, max(ys) + r


@dataclass
class Hole:
    x: float
    y: float
    d: float
    plated: bool
    func: str = ""                # X2: ViaDrill, ComponentDrill, CastellatedDrill, PressFit, ...
    slot: tuple[float, float, float, float] | None = None   # (x0, y0, x1, y1) for routed slots
    span: str = ""                # layer pair for blind/buried drill files, e.g. "1,2"


@dataclass
class Layer:
    name: str
    role: str                     # copper | mask | paste | legend | outline | drill | other
    side: str = ""                # top | bottom | inner | ""
    index: int = 0                # copper layer number (1 = top)
    attrs: dict[str, str] = field(default_factory=dict)
    shapes: list[Shape] = field(default_factory=list)
    holes: list[Hole] = field(default_factory=list)
    software: str = ""


# --------------------------------------------------------------------------- file classification

_EXT_ROLES = [   # (regex on lower-case file name, role, side)
    (r"\.(gtl|cmp|top)$|toplayer|f[._]cu|copper_top|top_copper|\.gtl\b", "copper", "top"),
    (r"\.(gbl|sol|bot)$|bottomlayer|b[._]cu|copper_bottom|bottom_copper", "copper", "bottom"),
    (r"\.(g\d{1,2}|gp\d{1,2}|g\d{1,2}l|in\d{1,2}|ly\d{1,2})$|in\d{1,2}[._]cu|inner\d|innerlayer\d|_l\d+\.gbr$|mid\d", "copper", "inner"),
    (r"\.(gts|stc)$|f[._]mask|topsoldermask|soldermask_top|top_solder_?mask|toppastemask_?no", "mask", "top"),
    (r"\.(gbs|sts)$|b[._]mask|bottomsoldermask|soldermask_bottom|bottom_solder_?mask", "mask", "bottom"),
    (r"\.(gtp|crc|tcream)$|f[._]paste|toppastemask|paste_top|top_paste", "paste", "top"),
    (r"\.(gbp|crs|bcream)$|b[._]paste|bottompastemask|paste_bottom|bottom_paste", "paste", "bottom"),
    (r"\.(gto|plc)$|f[._]silk|topsilk|silkscreen_top|top_silk|legend_top", "legend", "top"),
    (r"\.(gbo|pls)$|b[._]silk|bottomsilk|silkscreen_bottom|bottom_silk|legend_bottom", "legend", "bottom"),
    (r"\.(gko|gm1|gml|gm|dim|oln|out)$|edge[._]cuts|boardoutline|outline|profile|\.gm\d+$|mechanical1", "outline", ""),
    (r"\.(drl|xln|exc|drd|txt|tap|nc|xnc)$|drill", "drill", ""),
]


def _role_from_attrs(attrs: dict[str, str]) -> tuple[str, str, int] | None:
    ff = attrs.get("FileFunction", "")
    if not ff:
        return None
    parts = ff.split(",")
    head = parts[0].lower()
    if head == "copper":
        idx = int(re.sub(r"\D", "", parts[1]) or 0) if len(parts) > 1 else 0
        side = parts[2].lower() if len(parts) > 2 else ""
        side = {"top": "top", "bot": "bottom", "inr": "inner"}.get(side, side)
        return "copper", side, idx
    if head == "soldermask":
        return "mask", "top" if parts[1].lower().startswith("top") else "bottom", 0
    if head == "solderpaste" or head == "paste":
        return "paste", "top" if parts[1].lower().startswith("top") else "bottom", 0
    if head == "legend":
        return "legend", "top" if parts[1].lower().startswith("top") else "bottom", 0
    if head == "profile":
        return "outline", "", 0
    if head in ("plated", "nonplated", "mixedplating"):
        return "drill", "", 0
    if head.startswith("drillmap") or head in ("other", "componentoutline", "keepout", "assemblydrawing",
                                               "fabricationdrawing", "glue", "drawing", "courtyard"):
        return "other", "", 0
    return "other", "", 0


def classify(name: str, text: str) -> tuple[str, str, int, dict[str, str]]:
    attrs = dict(re.findall(r"(?:%|; #@! |G04 #@! )TF\.(\w+),([^*\n]*)", text[:20000]))
    if r := _role_from_attrs(attrs):
        return (*r, attrs)
    n = name.lower()
    if re.search(r"(drl_map|drill_map|map\.gbr|\.gbrjob$|\.pdf$|\.(png|jpg|txt)$)", n) and not re.search(
            r"\.(txt)$", n):
        return "other", "", 0, attrs
    if n.endswith(".txt") and not re.search(r"^[%M]|\nM48|^M48|\nT\d+C", text[:4000]):
        return "other", "", 0, attrs
    if re.search(r"(^|\n)M48|(^|\n);.*(drill|excellon)", text[:2000], re.I) and not re.search(r"%FS", text[:2000]):
        return "drill", "", 0, attrs
    for rx, role, side in _EXT_ROLES:
        if re.search(rx, n):
            if role == "copper" and side == "inner":
                m = re.search(r"(\d+)", Path(n).suffix) or re.search(r"in(\d+)", n)
                return role, side, (int(m[1]) + 1) if m else 0, attrs
            if role == "drill" and "%FS" in text:
                return "other", "", 0, attrs          # a drill drawing: Gerber drill files carry X2 attributes
            return role, side, 0, attrs
    return "other", "", 0, attrs


# --------------------------------------------------------------------------- gerber parsing

def _macro_value(expr: str, var: dict[str, float]) -> float:
    """Arithmetic in an aperture macro: numbers, $n, + - x / and brackets. The file is untrusted, so no eval."""
    tokens = re.findall(r"(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?|\$\d+|\S", expr)[::-1]
    if not tokens:
        return 0.0

    def value(level: int = 0) -> float:      # level 0: + and -, level 1: x and /, level 2: one operand
        if level < 2:
            v = value(level + 1)
            while tokens and tokens[-1] in ("+-", "xX/")[level]:
                op, w = tokens.pop(), value(level + 1)
                v = v + w if op == "+" else v - w if op == "-" else v * w if op in "xX" else v / w if w else 0.0
            return v
        t = tokens.pop() if tokens else ""
        if t in ("+", "-"):
            return value(2) if t == "+" else -value(2)
        if t == "(":
            v = value()
            if not tokens or tokens.pop() != ")":
                raise ValueError
            return v
        return var.get(t, 0.0) if t[:1] == "$" else float(t)

    try:
        if len(tokens) > 200:                # also limits how deep the brackets go
            raise ValueError
        v = value()
        if tokens or not abs(v) < 1e6:
            raise ValueError
        return v
    except ValueError:
        raise ValueError(f"can't read the aperture macro expression {expr.strip()[:80]!r}; "
                         "export the gerbers again") from None


def _aperture(shape: str, params: list[float], macros: dict[str, str], unit: float) -> tuple:
    """(width, height, centre x, centre y, parts) of an aperture; a macro needn't be centred on its flash point.
    The parts are its real shape around that centre: (exposed, points, radius), each drawn over the ones before.
    With a radius it is a disc around one point or a slot between two, without one a polygon."""
    p = params + [0.0] * 4
    box = lambda x, y, w, h: [(x - w / 2, y - h / 2), (x + w / 2, y - h / 2), (x + w / 2, y + h / 2), (x - w / 2, y + h / 2)]

    def ngon(n, x, y, d, rot=0.0):
        n = int(min(max(n, 3), 12))
        return [(x + d / 2 * math.cos(math.radians(rot + 360 * k / n)), y + d / 2 * math.sin(math.radians(rot + 360 * k / n)))
                for k in range(n)]

    hole = lambda d: (False, [(0, 0)], d / 2)
    parts = []
    if shape == "C":
        parts = [(True, [(0, 0)], p[0] / 2), hole(p[1])]
    elif shape == "R":
        parts = [(True, box(0, 0, p[0], p[1]), 0), hole(p[2])]
    elif shape == "O":
        r = min(p[0], p[1]) / 2
        parts = [(True, [(r - p[0] / 2, r - p[1] / 2), (p[0] / 2 - r, p[1] / 2 - r)], r), hole(p[2])]
    elif shape == "P":
        parts = [(True, ngon(p[1], 0, 0, p[0], p[2]), 0), hole(p[3])]
    var = {f"${i + 1}": v for i, v in enumerate(params)}
    for prim in macros.get(shape, "").split("*"):
        prim = prim.strip()
        if not prim or prim.startswith("0"):
            continue
        if prim.startswith("$"):        # variable definition $4=$1x0.5
            k, _, v = prim.partition("=")
            var[k.strip()] = _macro_value(v, var)
            continue
        code, on, *f = [_macro_value(t, var) for t in prim.split(",")] + [0.0] * 8
        r = 0.0
        if code == 1:                   # circle: diameter, x, y, rotation
            d, x, y, rot, *_ = f
            pts, r = [(x, y)], d / 2
        elif code in (2, 20):           # vector line: width, x0, y0, x1, y1, rotation
            w, x0, y0, x1, y1, rot, *_ = f
            k = w / 2 / (math.hypot(x1 - x0, y1 - y0) or 1)
            dx, dy = (y0 - y1) * k, (x1 - x0) * k
            pts = [(x0 + dx, y0 + dy), (x1 + dx, y1 + dy), (x1 - dx, y1 - dy), (x0 - dx, y0 - dy)]
        elif code in (21, 22):          # rectangle: width, height, its centre or lower left corner, rotation
            w, h, x, y, rot, *_ = f
            pts = box(x, y, w, h) if code == 21 else box(x + w / 2, y + h / 2, w, h)
        elif code == 4:                 # outline: n, x0, y0, ... xn, yn, rotation
            end = 2 * int(f[0]) + 3
            pts, rot = list(zip(f[1:end:2], f[2:end:2])), (f[end:] or [0])[0]
        elif code == 5:                 # polygon: corners, x, y, diameter, rotation
            pts, rot = ngon(*f[:4]), f[4]
        else:
            continue
        c, s = math.cos(math.radians(rot)), math.sin(math.radians(rot))      # about the flash point
        parts.append((on != 0, [(x * c - y * s, x * s + y * c) for x, y in pts], r))
    if not any(on for on, *_ in parts):
        parts = [(True, [(0, 0)], 0.25 / unit)]                              # unknown macro: a 0.5 mm dot
    xs = [(x + d) * unit for on, pts, r in parts if on for x, _ in pts for d in (-r, r)]
    ys = [(y + d) * unit for on, pts, r in parts if on for _, y in pts for d in (-r, r)]
    cx, cy = round((min(xs) + max(xs)) / 2, 6), round((min(ys) + max(ys)) / 2, 6)
    return max(xs) - min(xs), max(ys) - min(ys), cx, cy, [
        (on, [(x * unit - cx, y * unit - cy) for x, y in pts], r * unit) for on, pts, r in parts]


def parse_gerber(text: str) -> list[Shape]:
    # Allegro and OrCAD put several commands between one pair of %: %FSLAX25Y25*MOIN*%
    unit = 25.4 if re.search(r"[%*]\s*MOIN\*", text) else 1.0
    if re.search(r"G70\*", text) and not re.search(r"[%*]\s*MOMM\*", text):
        unit = 25.4
    xfmt = yfmt = (4, 6)          # integer and decimal digits
    if m := re.search(r"[%*]\s*FS\w*?X(\d)(\d)Y(\d)(\d)", text):
        xfmt, yfmt = (int(m[1]), int(m[2])), (int(m[3]), int(m[4]))
    lead_zero_omit = not re.search(r"[%*]\s*FST", text)   # L (omit leading) is the norm

    macros = {m[1]: m[2] for m in re.finditer(r"%AM([^*]+)\*(.*?)%", text, re.S)}
    shapes: list[Shape] = []
    aps: dict[str, tuple] = {}    # code: (function, template, *_aperture())
    ta: dict[str, str] = {}
    to: dict[str, str] = {}
    cur = None
    x = y = 0.0
    interp = 1
    quadrant_multi = True
    region: list[tuple[float, float]] | None = None
    dark = True
    step = None                   # step and repeat: (first shape, columns, rows, dx, dy)

    def end_step() -> None:
        nonlocal step
        if step:
            first, nx, ny, dx, dy = step
            block = shapes[first:]
            if nx * ny > 1 and nx * ny * max(len(block), 100) > 1_000_000:
                raise ValueError(f"step and repeat of {nx}x{ny} copies is too large to read; export a smaller panel")
            shapes.extend(replace(s, x=s.x + i * dx, y=s.y + j * dy, x0=s.x0 + i * dx, y0=s.y0 + j * dy,
                                  pts=s.pts and [(a + i * dx, b + j * dy) for a, b in s.pts])
                          for i in range(nx) for j in range(ny) if i or j for s in block)
        step = None

    def coord(v: str | None, fmt: tuple[int, int], prev: float) -> float:
        whole, dec = fmt
        if v is None:
            return prev
        neg = v.startswith("-")
        v = v.lstrip("+-")
        if "." in v:
            n = float(v)
        elif lead_zero_omit:
            n = int(v) / 10 ** dec
        else:
            n = int(v.ljust(whole + dec, "0")) / 10 ** dec      # trailing zeros omitted
        return (-n if neg else n) * unit

    # split into statements: extended commands %...% and plain word commands ending in *; Eagle's comments have a lone %
    for blk in re.finditer(r"%([^%]*)%|(G04[^*]*|[^%*]+)\*", text):
        if blk[1] is not None:
            for cmd in blk[1].split("*"):
                cmd = cmd.strip()
                if not cmd:
                    continue
                if m := re.match(r"ADD(\d+)([^,]+),?(.*)", cmd):
                    params = [float(p) for p in m[3].split("X") if p.strip()]
                    aps[m[1]] = (ta.get("AperFunction", ""), m[2], *_aperture(m[2], params, macros, unit))
                elif cmd.startswith("TA"):
                    k, _, v = cmd[2:].lstrip(".").partition(",")
                    ta[k] = v
                elif cmd.startswith("TO"):
                    k, _, v = cmd[2:].lstrip(".").partition(",")
                    to[k] = v
                elif cmd.startswith("TD"):
                    k = cmd[2:].lstrip(".").strip()
                    if not k:
                        ta.clear(); to.clear()
                    else:
                        ta.pop(k, None); to.pop(k, None)
                elif cmd.startswith("LP"):
                    dark = cmd[2:3] != "C"
                elif cmd.startswith("SR"):
                    end_step()
                    v = dict(re.findall(r"([XYIJ])([\d.]+)", cmd))
                    step = (len(shapes), int(float(v.get("X", 1))), int(float(v.get("Y", 1))),
                            float(v.get("I", 0)) * unit, float(v.get("J", 0)) * unit)
            continue
        st = blk[2].strip()
        if not st:
            continue
        if st.startswith("G04"):
            if m := re.match(r"G04 #@! T([AOD])\.?(\w*),?(.*)", st):
                kind, k, v = m[1], m[2], m[3]
                if kind == "A":
                    ta[k] = v
                elif kind == "O":
                    to[k] = v
                elif not k:
                    ta.clear(); to.clear()
                else:
                    ta.pop(k, None); to.pop(k, None)
            continue
        for g in re.findall(r"G0?(\d+)", st):
            g = int(g)
            if g in (1, 2, 3):
                interp = g
            elif g == 36:
                region = []
            elif g == 37:
                if region and len(region) >= 3:
                    xs = [p[0] for p in region]; ys = [p[1] for p in region]
                    shapes.append(Shape("region", (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2,
                                        max(xs) - min(xs), max(ys) - min(ys), pts=region,
                                        func=ta.get("AperFunction", ""), ref=_ref(to), pin=_pin(to),
                                        net=to.get("N", ""), dark=dark))
                region = None
            elif g == 74:
                quadrant_multi = False
            elif g == 75:
                quadrant_multi = True
        if m := re.search(r"(?:^|G54|[^0-9])D(\d{2,})$", st):
            if int(m[1]) >= 10:
                cur = m[1]
                continue
        m = re.search(r"(?:X([+-]?[\d.]+))?(?:Y([+-]?[\d.]+))?(?:I([+-]?[\d.]+))?(?:J([+-]?[\d.]+))?(?:D0?([123]))?$", st)
        if not m or not any(m.groups()):
            continue
        nx = coord(m[1], xfmt, x)
        ny = coord(m[2], yfmt, y)
        op = m[5]
        if op is None:
            op = "1" if interp in (1, 2, 3) and (m[1] or m[2]) else None
        if op == "2":
            if region is not None:
                region.append((nx, ny))
        elif op == "1":
            if region is not None:
                if not region:
                    region.append((x, y))
                if interp in (2, 3):
                    i = coord(m[3], xfmt, 0.0)
                    j = coord(m[4], yfmt, 0.0)
                    region += _arc_points(x, y, nx, ny, i, j, interp == 2, quadrant_multi)[1:]
                else:
                    region.append((nx, ny))
            elif cur in aps:
                fn, _, w, *_ = aps[cur]         # an aperture keeps the attributes it was defined with
                if interp in (2, 3):
                    i = coord(m[3], xfmt, 0.0)
                    j = coord(m[4], yfmt, 0.0)
                    pts = _arc_points(x, y, nx, ny, i, j, interp == 2, quadrant_multi)
                    shapes.append(Shape("arc", nx, ny, w, w, x, y, pts=pts, func=fn, ref=_ref(to),
                                        pin=_pin(to), net=to.get("N", ""), dark=dark))
                else:
                    shapes.append(Shape("draw", nx, ny, w, w, x, y, func=fn, ref=_ref(to), pin=_pin(to),
                                        net=to.get("N", ""), dark=dark))
        elif op == "3" and cur in aps:
            afn, tmpl, w, h, cx, cy, parts = aps[cur]
            shapes.append(Shape("flash", nx + cx, ny + cy, w, h, nx, ny, func=afn or ta.get("AperFunction", ""),
                                ap=tmpl, ref=_ref(to), pin=_pin(to), net=to.get("N", ""), dark=dark, parts=parts))
        x, y = nx, ny
    end_step()
    return shapes


def _ref(to: dict[str, str]) -> str:
    if "P" in to:
        return to["P"].split(",")[0]
    return to.get("C", "")


def _pin(to: dict[str, str]) -> str | None:
    return (to["P"] + ",").split(",")[1] if "P" in to else None


def _arc_points(x0, y0, x1, y1, i, j, cw, multi):
    if multi:
        cx, cy = x0 + i, y0 + j
    else:   # single quadrant: offsets are unsigned; pick the centre that fits
        best = None
        for sx in (1, -1):
            for sy in (1, -1):
                cx, cy = x0 + sx * abs(i), y0 + sy * abs(j)
                err = abs(math.hypot(x1 - cx, y1 - cy) - math.hypot(x0 - cx, y0 - cy))
                if best is None or err < best[0]:
                    best = (err, cx, cy)
        _, cx, cy = best
    r = math.hypot(x0 - cx, y0 - cy)
    a0 = math.atan2(y0 - cy, x0 - cx)
    a1 = math.atan2(y1 - cy, x1 - cx)
    if cw:
        while a1 >= a0:
            a1 -= 2 * math.pi
    else:
        while a1 <= a0:
            a1 += 2 * math.pi
    if abs(x0 - x1) < 1e-9 and abs(y0 - y1) < 1e-9 and multi:
        a1 = a0 + (-2 * math.pi if cw else 2 * math.pi)   # full circle
    return arc(cx, cy, r, a0, a1)


def arc(cx, cy, r, a0, a1, n=16) -> list[tuple[float, float]]:
    """Points on an arc from angle a0 to a1, including its leftmost, topmost, ... points: they set the board size."""
    q = math.pi / 2
    extremes = [k * q for k in range(math.ceil(min(a0, a1) / q), math.floor(max(a0, a1) / q) + 1)]
    angles = {round(a, 9) for a in [a0 + (a1 - a0) * k / n for k in range(n + 1)] + extremes}
    return [(cx + r * math.cos(a), cy + r * math.sin(a)) for a in sorted(angles, reverse=a1 < a0)]


# --------------------------------------------------------------------------- excellon parsing

def parse_excellon(text: str, name: str = "") -> tuple[list[Hole], dict[str, str]]:
    attrs = dict(re.findall(r"; #@! TF\.(\w+),([^\n]*)", text))
    ff = attrs.get("FileFunction", "")
    n = name.lower()
    plated = not (re.search(r"npth|non.?plated|unplated|nonplated", n) or ff.lower().startswith("nonplated"))
    if ff.lower().startswith("mixedplating"):
        plated = True
    span = ""
    if m := re.match(r"(?:Plated|NonPlated),(\d+),(\d+),(\w+)", ff):
        span = f"{m[1]},{m[2]}" if m[3].lower() in ("blind", "buried") else ""
    unit = 25.4 if re.search(r"^\s*(INCH|M72)", text, re.M) else 1.0
    if re.search(r"^\s*(METRIC|M71)", text, re.M):
        unit = 1.0
    # coordinate format for integer coordinates (no decimal point)
    lz = re.search(r"^\s*(?:INCH|METRIC),\s*(LZ|TZ)", text, re.M)
    fmt_int = (2, 4) if unit == 25.4 else (3, 3)
    if m := re.search(r";\s*(?:FILE_)?FORMAT\s*=?\s*\{?\s*(\d)[:.](\d)", text):   # KiCad ={2:4/, Altium =2:5
        fmt_int = (int(m[1]), int(m[2]))
    elif m := re.search(r"^\s*(?:INCH|METRIC),(?:LZ|TZ),(0+)\.(0+)", text, re.M):
        fmt_int = (len(m[1]), len(m[2]))
    tools: dict[str, tuple[float, str]] = {}
    holes: list[Hole] = []
    cur = None
    tool_fn = section = ""
    x = y = 0.0
    routing = False
    route_start = None
    plated_flags: dict[str, bool] = {}

    def num(v: str, prev: float) -> float:
        if v is None:
            return prev
        if "." in v:
            return float(v) * unit
        neg = v.startswith("-")
        v = v.lstrip("+-")
        whole, dec = fmt_int
        if lz and lz[1] == "TZ":       # trailing zeros kept, leading omitted
            val = int(v) / 10 ** dec
        else:                           # leading zeros kept (LZ) or default
            val = int(v.ljust(whole + dec, "0")) / 10 ** dec if lz and lz[1] == "LZ" else int(v) / 10 ** dec
        return (-val if neg else val) * unit

    for raw in text.splitlines():
        line = raw.strip()
        if m := re.match(r"; #@! TA\.AperFunction,(.*)", line):
            tool_fn = m[1]
            continue
        if m := re.match(r";\s*TYPE=(NON_)?PLATED", line):      # Altium: for the tools that follow
            section = "nonplated" if m[1] else "plated"
            continue
        if line.startswith(";"):
            continue
        if m := re.match(r"T(\d+)(?:F\d+)?(?:S\d+)?C([\d.]+)", line):
            tools[m[1].lstrip("0") or "0"] = (float(m[2]) * unit, tool_fn)
            f = tool_fn.lower() or section
            if "nonplated" in f:
                plated_flags[m[1].lstrip("0") or "0"] = False
            elif "plated" in f:
                plated_flags[m[1].lstrip("0") or "0"] = True
            tool_fn = ""
            continue
        if m := re.fullmatch(r"T(\d+)", line):
            cur = m[1].lstrip("0") or "0"
            continue
        if line in ("M15",):
            routing = True
            route_start = (x, y)
            continue
        if line in ("M16", "M17"):
            routing = False
            continue
        if m := re.match(r"(G0[0-3])?(?:X([+-]?[\d.]+))?(?:Y([+-]?[\d.]+))?(?:G85X([+-]?[\d.]+)Y([+-]?[\d.]+))?", line):
            if not (m[2] or m[3]):
                continue
            nx, ny = num(m[2], x), num(m[3], y)
            if cur in tools:
                d, fn = tools[cur]
                pl = plated_flags.get(cur, plated)
                if m[4] is not None:      # G85 slot
                    ex, ey = num(m[4], nx), num(m[5], ny)
                    holes.append(Hole((nx + ex) / 2, (ny + ey) / 2, d, pl, fn, (nx, ny, ex, ey), span))
                    x, y = ex, ey
                    continue
                if m[1] == "G00":
                    x, y = nx, ny
                    continue
                if routing or m[1] in ("G01", "G02", "G03"):
                    holes.append(Hole((x + nx) / 2, (y + ny) / 2, d, pl, fn, (x, y, nx, ny), span))
                else:
                    holes.append(Hole(nx, ny, d, pl, fn, None, span))
            x, y = nx, ny
    return holes, attrs


def _drilled(shapes: list[Shape], attrs: dict[str, str]) -> list[Hole]:
    """The holes of a drill file in Gerber format: flashes are holes, draws are slots."""
    plated = not attrs.get("FileFunction", "").lower().startswith("nonplated")
    return [Hole((s.x0 + s.x) / 2, (s.y0 + s.y) / 2, s.w, plated, s.func, (s.x0, s.y0, s.x, s.y)) if s.kind == "draw"
            else Hole(s.x, s.y, s.w, plated, s.func) for s in shapes if s.kind in ("flash", "draw")]


# --------------------------------------------------------------------------- loading

BAD_ZIP = (zipfile.BadZipFile, zlib.error, RuntimeError)        # RuntimeError: a password, an unknown compression


def _read_files(path: str | Path) -> list[tuple[str, str]]:
    path = Path(path)
    out = []
    if path.is_dir():
        for f in sorted(path.rglob("*")):
            if f.is_file() and f.stat().st_size < 50_000_000:
                out.append((str(f.relative_to(path)), f.read_bytes().decode(errors="replace")))
        return out
    try:
        with zipfile.ZipFile(path) as z:
            for n in z.namelist():
                if n.lower().endswith(("/", ".zip")) or "__MACOSX" in n:
                    continue
                out.append((n, z.read(n).decode(errors="replace")))
    except BAD_ZIP as e:
        raise ValueError(f"{path.name}: {e}") from None
    return out


def load(path: str | Path) -> list[Layer]:
    layers: list[Layer] = []
    for name, text in _read_files(path):
        role, side, idx, attrs = classify(name, text)
        soft = attrs.get("GenerationSoftware", "")
        if not soft and (m := re.search(r"(KiCad|Altium|EasyEDA|EAGLE|Eagle|Pads|Allegro|DipTrace|Proteus)", text[:3000])):
            soft = m[1]
        lay = Layer(name, role, side, idx, attrs, software=soft)
        try:
            if role == "drill" and "%FS" in text:       # KiCad's "Gerber X2" drill files
                lay.holes = _drilled(parse_gerber(text), attrs)
            elif role == "drill":
                lay.holes, dattrs = parse_excellon(text, name)
                lay.attrs.update(dattrs)
            elif role in ("copper", "mask", "paste", "legend", "outline"):
                if "%FS" not in text and "FSLA" not in text:
                    continue
                lay.shapes = parse_gerber(text)
            else:
                continue
        except ValueError as e:
            raise ValueError(f"{name}: {e}") from None
        layers.append(lay)
    # number copper layers: top 1, inner in order, bottom last
    cu = [l for l in layers if l.role == "copper"]
    inner = sorted([l for l in cu if l.side == "inner"], key=lambda l: (l.index, l.name))
    n = len(cu)
    for l in cu:
        if l.side == "top":
            l.index = 1
        elif l.side == "bottom":
            l.index = n
    for k, l in enumerate(inner):
        l.index = k + 2
    return layers
