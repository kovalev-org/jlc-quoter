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
from dataclasses import dataclass, field, replace
from pathlib import Path


@dataclass
class Shape:
    kind: str                     # flash | draw | arc | region
    x: float                      # flash: centre; draw/arc: end; region: centre of bbox
    y: float
    w: float = 0.0                # flash: aperture width (bbox); draw: line width
    h: float = 0.0
    x0: float = 0.0               # draw/arc: start
    y0: float = 0.0
    pts: list[tuple[float, float]] | None = None   # region outline / arc samples
    func: str = ""                # X2 aperture function (SMDPad, ViaPad, Conductor, ...)
    ap: str = ""                  # aperture template: C, R, O, P or a macro name
    ref: str = ""                 # X2 component (TO.C or TO.P)
    pin: str = ""
    net: str = ""
    dark: bool = True             # polarity (LPD / LPC)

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
    if head in ("plated", "nonplated"):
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


def _aperture_size(shape: str, params: list[float], macros: dict[str, str]) -> tuple[float, float]:
    if shape == "C" and params:
        return params[0], params[0]
    if shape in ("R", "O") and len(params) >= 2:
        return params[0], params[1]
    if shape == "P" and params:
        return params[0], params[0]
    body = macros.get(shape, "")
    xs: list[float] = []
    ys: list[float] = []
    var = {f"${i + 1}": v for i, v in enumerate(params)}

    for prim in body.split("*"):
        prim = prim.strip()
        if not prim or prim.startswith("0"):
            continue
        if prim.startswith("$"):        # variable definition $4=$1x0.5
            k, _, v = prim.partition("=")
            var[k.strip()] = _macro_value(v, var)
            continue
        f = [_macro_value(t, var) for t in prim.split(",")]
        code = int(f[0]) if f else -1
        if code == 1 and len(f) >= 5:                   # circle: exp, dia, x, y
            d, cx, cy = f[2], f[3], f[4]
            xs += [cx - d / 2, cx + d / 2]; ys += [cy - d / 2, cy + d / 2]
        elif code in (20, 2) and len(f) >= 7:           # vector line: exp, w, x1, y1, x2, y2
            w = f[2]
            xs += [f[3] - w / 2, f[5] + w / 2, f[3] + w / 2, f[5] - w / 2]
            ys += [f[4] - w / 2, f[6] + w / 2, f[4] + w / 2, f[6] - w / 2]
        elif code == 21 and len(f) >= 6:                # centre line: exp, w, h, cx, cy
            xs += [f[4] - f[2] / 2, f[4] + f[2] / 2]; ys += [f[5] - f[3] / 2, f[5] + f[3] / 2]
        elif code == 4 and len(f) >= 3:                 # outline: exp, n, x0, y0, ...
            n = int(f[2])
            pts = f[3:3 + 2 * (n + 1)]
            xs += pts[0::2]; ys += pts[1::2]
        elif code == 5 and len(f) >= 6:                 # polygon: exp, n, cx, cy, dia
            d = f[5]
            xs += [f[3] - d / 2, f[3] + d / 2]; ys += [f[4] - d / 2, f[4] + d / 2]
    if xs and ys:
        return max(xs) - min(xs), max(ys) - min(ys)
    return 0.5, 0.5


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
    aps: dict[str, tuple[float, float, str]] = {}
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
                    params = [float(p) * unit for p in m[3].split("X") if p.strip()] if m[3] else []
                    if m[2] not in ("C", "R", "O", "P"):
                        params = [float(p) for p in m[3].split("X") if p.strip()] if m[3] else []
                        w, h = _aperture_size(m[2], params, macros)
                        w, h = w * unit, h * unit
                    else:
                        w, h = _aperture_size(m[2], params, macros)
                    aps[m[1]] = (w, h, ta.get("AperFunction", ""), m[2])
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
                w, _, fn, _ = aps[cur]          # an aperture keeps the attributes it was defined with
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
            w, h, afn, tmpl = aps[cur]
            shapes.append(Shape("flash", nx, ny, w, h, func=afn or ta.get("AperFunction", ""), ap=tmpl, ref=_ref(to),
                                pin=_pin(to), net=to.get("N", ""), dark=dark))
        x, y = nx, ny
    end_step()
    return shapes


def _ref(to: dict[str, str]) -> str:
    if "P" in to:
        return to["P"].split(",")[0]
    return to.get("C", "")


def _pin(to: dict[str, str]) -> str:
    p = to.get("P", "").split(",")
    return p[1] if len(p) > 1 else ""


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
    if m := re.search(r";\s*FORMAT\s*\{?\s*(\d)[:.](\d)", text):
        fmt_int = (int(m[1]), int(m[2]))
    tools: dict[str, tuple[float, str]] = {}
    holes: list[Hole] = []
    cur = None
    tool_fn = ""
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
        if line.startswith(";"):
            continue
        if m := re.match(r"T(\d+)(?:F\d+)?(?:S\d+)?C([\d.]+)", line):
            tools[m[1].lstrip("0") or "0"] = (float(m[2]) * unit, tool_fn)
            f = tool_fn.lower()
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


# --------------------------------------------------------------------------- loading

def _read_files(path: str | Path) -> list[tuple[str, str]]:
    path = Path(path)
    out = []
    if path.is_dir():
        for f in sorted(path.rglob("*")):
            if f.is_file() and f.stat().st_size < 50_000_000:
                out.append((str(f.relative_to(path)), f.read_bytes().decode(errors="replace")))
        return out
    with zipfile.ZipFile(path) as z:
        for n in z.namelist():
            if n.endswith("/") or "__MACOSX" in n:
                continue
            data = z.read(n)
            if n.lower().endswith(".zip"):
                continue
            out.append((n, data.decode(errors="replace")))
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
            if role == "drill":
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
