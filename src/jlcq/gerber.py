"""Minimal RS-274X / Excellon writer for synthetic quote-probe boards.

Boards are plain rectangles with copper pours (bare-board probes) or grids of
footprints (assembly probes). Units: mm. Output uses Altium/Protel file extensions
(board.GTL, board.G1, ...), which JLC's uploader recognizes.
"""

from __future__ import annotations

import zipfile
from dataclasses import dataclass, field
from pathlib import Path


def _c(v: float) -> str:
    return str(int(round(v * 1_000_000)))


class Gerber:
    def __init__(self, function: str, polarity: str = "Positive"):
        self.function = function
        self.polarity = polarity
        self.apertures: dict[str, int] = {}
        self.body: list[str] = []
        self._cur: int | None = None

    def _ap(self, shape: str) -> None:
        if shape not in self.apertures:
            self.apertures[shape] = 10 + len(self.apertures)
        code = self.apertures[shape]
        if self._cur != code:
            self.body.append(f"D{code}*")
            self._cur = code

    def flash(self, shape: str, x: float, y: float) -> None:
        self._ap(shape)
        self.body.append(f"X{_c(x)}Y{_c(y)}D03*")

    def line(self, shape: str, pts: list[tuple[float, float]]) -> None:
        self._ap(shape)
        (x0, y0), *rest = pts
        self.body.append(f"X{_c(x0)}Y{_c(y0)}D02*")
        self.body += [f"X{_c(x)}Y{_c(y)}D01*" for x, y in rest]

    def region(self, pts: list[tuple[float, float]]) -> None:
        self.body.append("G36*")
        (x0, y0), *rest = pts
        self.body.append(f"X{_c(x0)}Y{_c(y0)}D02*")
        self.body += [f"X{_c(x)}Y{_c(y)}D01*" for x, y in rest + [(x0, y0)]]
        self.body.append("G37*")

    def polarity_clear(self, clear: bool) -> None:
        self.body.append("%LPC*%" if clear else "%LPD*%")

    def text(self) -> str:
        head = [
            "G04 jlcq synthetic probe board*",
            f"%TF.FileFunction,{self.function}*%",
            f"%TF.FilePolarity,{self.polarity}*%",
            "%FSLAX46Y46*%",
            "%MOMM*%",
            "%LPD*%",
            "G01*",
        ]
        for shape, code in self.apertures.items():
            head.append(f"%ADD{code}{shape}*%")
        return "\n".join(head + self.body + ["M02*", ""])


def excellon(holes: list[tuple[float, float, float]], plated: bool, layers: int = 2) -> str:
    """holes: (x, y, diameter), drilled through all layers."""
    tools = sorted({d for _, _, d in holes})
    out = ["M48", f"; jlcq synthetic probe board, {'PTH' if plated else 'NPTH'}",
           f"; #@! TF.FileFunction,{'Plated' if plated else 'NonPlated'},1,{layers},{'PTH' if plated else 'NPTH'}",
           "FMAT,2", "METRIC"]
    out += [f"T{i + 1}C{d:.3f}" for i, d in enumerate(tools)]
    out += ["%", "G90", "G05"]
    for i, d in enumerate(tools):
        out.append(f"T{i + 1}")
        out += [f"X{x:.3f}Y{y:.3f}" for x, y, dd in holes if dd == d]
    out += ["M30", ""]
    return "\n".join(out)


# ---------------------------------------------------------------------------
# Footprints and parts
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Footprint:
    name: str
    pads: tuple[tuple[float, float, str, float], ...]   # (dx, dy, aperture, drill or 0)
    pitch: tuple[float, float]                           # grid cell (w, h) for placement


R0603 = Footprint("0603", ((-0.825, 0.0, "R,0.800000X0.950000", 0.0),
                           (0.825, 0.0, "R,0.800000X0.950000", 0.0)), (3.0, 2.2))
HDR_1X10 = Footprint("HDR-1x10-2.54", tuple(
    (i * 2.54 - 4.5 * 2.54, 0.0, "C,1.700000" if i else "R,1.700000X1.700000", 1.0) for i in range(10)
), (27.0, 4.0))


@dataclass
class Part:
    ref: str
    lcsc: str
    comment: str
    fp: Footprint
    x: float
    y: float
    side: str = "top"   # top | bottom
    rot: float = 0.0

    @property
    def tht(self) -> bool:
        return any(d for *_, d in self.fp.pads)


@dataclass
class Board:
    name: str
    w: float
    h: float
    layers: int = 2
    parts: list[Part] = field(default_factory=list)
    pour: bool = True

    def files(self) -> dict[str, str]:
        w, h, L = self.w, self.h, self.layers
        n = "board"  # neutral base name: digits like "4L-100x100" confuse layer auto-detection
        files: dict[str, str] = {}
        outline = Gerber("Profile,NP")
        outline.line("C,0.100000", [(0, 0), (w, 0), (w, h), (0, h), (0, 0)])
        files[f"{n}.GM1"] = outline.text()

        npth = []
        if min(w, h) >= 20:
            m = 4.0
            npth = [(m, m, 3.2), (w - m, m, 3.2), (w - m, h - m, 3.2), (m, h - m, 3.2)]
        vias: list[tuple[float, float, float]] = []
        if L >= 2 and self.pour:
            nx, ny = max(1, int(w // 15)), max(1, int(h // 15))
            vias = [((i + 0.5) * w / nx, (j + 0.5) * h / ny, 0.3) for i in range(nx) for j in range(ny)]
        tht_holes = [(p.x + dx, p.y + dy, d) for p in self.parts for dx, dy, _, d in p.fp.pads if d]

        def copper(function: str, side: str | None) -> str:
            g = Gerber(function)
            if self.pour:
                inset = min(1.0, min(w, h) / 6)
                g.region([(inset, inset), (w - inset, inset), (w - inset, h - inset), (inset, h - inset)])
                if npth:
                    g.polarity_clear(True)
                    for x, y, _ in npth:
                        g.flash("C,4.200000", x, y)
                    g.polarity_clear(False)
                for x, y, _ in vias:
                    g.flash("C,0.600000", x, y)
            for p in self.parts:
                for dx, dy, ap, d in p.fp.pads:
                    if d or p.side == side:
                        g.flash(ap, p.x + dx, p.y + dy)
            return g.text()

        def mask(function: str, side: str) -> str:
            g = Gerber(function, "Negative")
            for p in self.parts:
                for dx, dy, ap, d in p.fp.pads:
                    if d or p.side == side:
                        g.flash(_grow(ap, 0.1), p.x + dx, p.y + dy)
            if not self.parts and side == "top":   # a few exposed test pads on bare boards
                for i in range(min(4, int(w // 6))):
                    g.flash("R,1.500000X1.500000", 3 + i * 3, h / 2)
            return g.text()

        def paste(function: str, side: str) -> str:
            g = Gerber(function)
            for p in self.parts:
                if p.side == side and not p.tht:
                    for dx, dy, ap, _ in p.fp.pads:
                        g.flash(ap, p.x + dx, p.y + dy)
            return g.text()

        def silk(function: str, side: str) -> str:
            g = Gerber(function)
            if min(w, h) > 6:
                g.line("C,0.150000", [(1.5, 1.5), (w - 1.5, 1.5), (w - 1.5, h - 1.5), (1.5, h - 1.5), (1.5, 1.5)])
            return g.text()

        files[f"{n}.GTL"] = copper("Copper,L1,Top", "top")
        files[f"{n}.GTS"] = mask("Soldermask,Top", "top")
        files[f"{n}.GTO"] = silk("Legend,Top", "top")
        if any(p.side == "top" and not p.tht for p in self.parts):
            files[f"{n}.GTP"] = paste("Paste,Top", "top")
        if L >= 2:
            for i in range(1, L - 1):
                files[f"{n}.G{i}"] = copper(f"Copper,L{i + 1},Inr", None)
            files[f"{n}.GBL"] = copper(f"Copper,L{L},Bot", "bottom")
            files[f"{n}.GBS"] = mask("Soldermask,Bot", "bottom")
            if any(p.side == "bottom" for p in self.parts):
                files[f"{n}.GBO"] = silk("Legend,Bot", "bottom")
                files[f"{n}.GBP"] = paste("Paste,Bot", "bottom")
        if vias or tht_holes:
            files[f"{n}-PTH.drl"] = excellon(vias + tht_holes, plated=True, layers=L)
        if npth:
            files[f"{n}-NPTH.drl"] = excellon(npth, plated=False, layers=L)
        return files

    def bom_csv(self) -> str:
        groups: dict[tuple[str, str, str], list[str]] = {}
        for p in self.parts:
            groups.setdefault((p.comment, p.fp.name, p.lcsc), []).append(p.ref)
        rows = ["Comment,Designator,Footprint,LCSC Part #"]
        rows += [f'{c},"{",".join(refs)}",{fp},{lcsc}' for (c, fp, lcsc), refs in groups.items()]
        return "\n".join(rows) + "\n"

    def cpl_csv(self) -> str:
        rows = ["Designator,Mid X,Mid Y,Layer,Rotation"]
        rows += [f"{p.ref},{p.x:.3f}mm,{p.y:.3f}mm,{p.side.capitalize()},{p.rot:g}" for p in self.parts]
        return "\n".join(rows) + "\n"

    def write(self, out_dir: Path) -> list[Path]:
        out_dir.mkdir(parents=True, exist_ok=True)
        z = out_dir / f"{self.name}.zip"
        with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
            for fname, text in self.files().items():
                zf.writestr(fname, text)
        written = [z]
        if self.parts:
            for suffix, text in (("bom", self.bom_csv()), ("cpl", self.cpl_csv())):
                f = out_dir / f"{self.name}_{suffix}.csv"
                f.write_text(text)
                written.append(f)
        return written


def _grow(ap: str, by: float) -> str:
    kind, dims = ap.split(",")
    vals = [float(v) + 2 * by for v in dims.split("X")]
    return f"{kind}," + "X".join(f"{v:.6f}" for v in vals)
