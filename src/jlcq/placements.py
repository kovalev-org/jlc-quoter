"""Read BOM and placement CSVs and recognize centred footprints in plain Gerbers."""
from __future__ import annotations

import codecs
import csv
import io
import math
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from . import gerbers


@dataclass(frozen=True)
class Placement:
    side: str
    x: float | None
    y: float | None
    angle: float
    repeated: bool = False      # the file has this reference more than once


def _column(name: str) -> str:
    """'JLCPCB Part #（optional）', as in JLC's sample BOM -> 'jlcpcb part #'."""
    name = unicodedata.normalize("NFKC", name).strip().lower()
    return " ".join(name.removesuffix("(optional)").split())


def read_rows(raw: bytes, columns: set[str], name) -> list[dict[str, str]]:
    """Rows of a BOM or CPL file, keyed by lower-case column name. Comma, semicolon or tab separated;
    UTF-8, UTF-16 with a byte-order mark (EasyEDA) or Windows-1252. Skips empty rows and the lines
    above the header (Altium), which is the first line with one of `columns`."""
    if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        text = raw.decode("utf-16")
    else:
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("cp1252", errors="replace")
    if "\0" in text:
        raise ValueError(f"{name}: not a text file. Export it as CSV.")
    if not text.strip():
        return []

    def table(lines):
        sep = max(",;\t", key=lines[0].count)
        return csv.reader(lines, delimiter=sep, skipinitialspace=True)

    lines = list(io.StringIO(text, newline=""))
    start = next((i for i, line in enumerate(lines) if columns & set(map(_column, next(table([line]))))), None)
    if start is None:
        raise ValueError(f"{name}: no header line found. Name a column Designator.")
    reader = table(lines[start:])
    header = list(map(_column, next(reader)))
    rows = []
    for cells in reader:
        cells = [c.strip() for c in cells]
        if any(cells[len(header):]):
            raise ValueError(f"{name}: line {start + reader.line_num} has more cells than the header. "
                             'Put quotes around cells that contain the separator, like "R1,R2".')
        if any(cells):
            row = dict.fromkeys(header, "")
            row.update((k, v) for k, v in zip(header, cells) if v)
            rows.append(row)
    return rows


def board_side(text: str) -> str:
    """'Bottom', 'BottomLayer', 'B.Cu', 'B' -> 'bottom'."""
    return "bottom" if text.lower().startswith("b") else "top"


def _mm(r: dict[str, str], axis: str) -> float | None:
    """Coordinate in mm. Altium has the unit in the column name: 'Center-X(mm)', 'Center-X(mil)'."""
    for column in ("mid" + axis, "pos" + axis, "center" + axis):
        for unit in ("", "mm", "mil"):
            if s := r.get(f"{column}({unit})" if unit else column):
                m = re.fullmatch(r"([+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?)\s*(mm|mil|in)?", s.lower())
                if not m:
                    raise ValueError(f"can't read {axis.upper()} position {s!r}. Use e.g. 12.5 or 12.5mm.")
                return float(m[1]) * {"mil": .0254, "in": 25.4}.get(m[2] or unit, 1)
    return None


def read_cpl(path: str | Path | None) -> dict[str, Placement]:
    out = {}
    if not path:
        return out
    for row in read_rows(Path(path).read_bytes(), {"designator", "ref", "reference"}, path):
        r = {re.sub(r"[ _-]", "", k): v for k, v in row.items()}
        ref = r.get("designator") or r.get("ref") or r.get("reference")
        if not ref:
            raise ValueError(f"{path}: missing CPL designator")
        side = board_side(r.get("layer") or r.get("side") or "")
        try:
            x, y = _mm(r, "x"), _mm(r, "y")
            angle = float(r.get("rotation") or r.get("rot") or 0)
        except ValueError as e:
            raise ValueError(f"{path}: {ref}: {e}") from None
        out[ref] = Placement(side, x, y, angle, repeated=ref in out)
    return out


def _point(s):
    return round(s.x, 2), round(s.y, 2)


def _regular(points):
    """A pair or two matching, evenly spaced rows centred on the CPL origin."""
    for row in (points, [(y, x) for x, y in points]):
        h = max(y for x, y in row)
        if h < .1 or any(abs(abs(y) - h) > .03 for x, y in row):
            continue
        left = sorted(x for x, y in row if y < 0)
        right = sorted(x for x, y in row if y > 0)
        if len(left) != len(right) or abs(left[0] + left[-1]) > .03:
            continue
        if any(abs(a - b) > .03 for a, b in zip(left, right)):
            continue
        if len(left) == 1:
            return True
        pitch = (left[-1] - left[0]) / (len(left) - 1)
        if pitch >= .2 and all(abs(x - left[0] - i*pitch) < .03 for i, x in enumerate(left)):
            return True
    return False


def infer_pads(path, placements: dict[str, Placement]) -> dict[str, int]:
    """Require aligned layers, independent copper lands and an isolated pattern.
    Never assign all pads by nearest origin. Reject clusters claimed by another origin.
    """
    layers = gerbers.load(path)
    holes = {_point(h) for l in layers for h in l.holes if h.plated and h.d >= .5}
    counts = {}
    for side in ("top", "bottom"):
        def centres(role):
            return {_point(s) for l in layers if l.side == side and l.role == role
                    for s in l.shapes if s.dark and s.kind in ("flash", "region")}
        exposed = centres("copper") & centres("mask")
        paste = centres("paste")
        lands = exposed & paste
        mask_sizes = {_point(s): (s.w, s.h) for l in layers if l.side == side and l.role == "mask"
                      for s in l.shapes if s.dark and s.kind == "flash"}
        locs = {ref: p for ref, p in placements.items()
                if p.side == side and p.x is not None and p.y is not None}
        for ref, p in locs.items():
            origin = _point(p)
            if ref.upper().startswith("TP") and origin in exposed:
                # Excellon inch rounding can shift the drill a few microns.
                if origin in lands or any(math.hypot(x-p.x, y-p.y) < .01 for x, y in holes):
                    counts[ref] = 1
                continue
            angle = math.radians(p.angle)
            c, s = math.cos(angle), math.sin(angle)

            def local(x, y):
                x, y = x - p.x, y - p.y
                return x*c + y*s, y*c - x*s

            centre = 0
            if origin in exposed:
                w, h = mask_sizes.get(origin, (0, 0))
                if not any(abs(x-p.x) < w/2 and abs(y-p.y) < h/2 for x, y in paste):
                    continue
                centre = 1
            # Use a square in the footprint frame. A circular search can
            # accept just the inner pins of a dual-row IC.
            candidates = (local(x, y) for x, y in lands if (x, y) != origin
                          and abs(x-p.x) <= 21 and abs(y-p.y) <= 21)
            nearby = sorted((max(map(abs, pt)), pt) for pt in candidates)
            if len(nearby) < 2:
                continue
            matches = []
            for n in range(2, min(128, len(nearby)) + 1, 2):
                radius = nearby[n-1][0]
                if radius > 14 or (n == 2 and radius > 2.5):
                    continue
                if n < len(nearby) and nearby[n][0] < radius + .35:
                    continue
                points = [pt for _, pt in nearby[:n]]
                if _regular(points):
                    matches.append((n, radius))
            if len(matches) != 1:
                continue
            n, radius = matches[-1]
            if any(max(map(abs, local(q.x, q.y))) <= radius + .35
                   for other, q in locs.items() if other != ref):
                continue
            counts[ref] = n + centre
    return counts
