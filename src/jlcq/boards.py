"""Synthetic probe boards: gerber zips (+ BOM/CPL for assembly) and a matching
observation template with the spec pre-filled for each quote to request."""

from __future__ import annotations

import math
from datetime import date
from pathlib import Path

from . import probe
from .gerber import HDR_1X10, R0603, Board, Part

# LCSC parts. Basic/extended status is JLC's call and can change: check what the
# quote page reports and correct unique_basic / unique_extended in the plan if needed.
BASIC_R = [
    ("C25804", "10k"),
    ("C21190", "1k"),
    ("C22775", "100R"),
    ("C23186", "5.1k"),
    ("C14663", "100nF"),
]
HEADER = ("C57369", "Header 1x10 2.54mm")   # THT, wave/manual soldered; likely extended


def _grid(n: int, fp, x0: float, y0: float, cols: int, side: str, start: int, values) -> list[Part]:
    parts = []
    for i in range(n):
        lcsc, val = values[i % len(values)]
        r, c = divmod(i, cols)
        parts.append(Part(f"{'C' if val.endswith('F') else 'R'}{start + i}", lcsc, val, fp,
                          x0 + c * fp.pitch[0], y0 + r * fp.pitch[1], side))
    return parts


def _sized_for(n: int, cols: int, fp, min_w=50.0, min_h=50.0, margin=8.0) -> tuple[float, float]:
    rows = math.ceil(n / cols)
    return max(min_w, cols * fp.pitch[0] + 2 * margin), max(min_h, rows * fp.pitch[1] + 2 * margin)


def pcba_boards() -> list[tuple[Board, dict]]:
    """(board, pcba spec facts) for each assembly probe."""
    out = []

    def resistors(name: str, n: int, values, cols=10, layers=2):
        w, h = _sized_for(n, cols, R0603)
        b = Board(name, w, h, layers, pour=False)
        b.parts = _grid(n, R0603, 8 + 1, 8 + 1, cols, "top", 1, values)
        return b

    # joint sweep, one unique basic part
    for n in (10, 100, 400):
        b = resistors(f"pcba-r{n}", n, BASIC_R[:1], cols=20 if n > 100 else 10)
        out.append((b, dict(smt_joints=2 * n, unique_basic=1)))
    # unique-part sweep at constant joints
    b = resistors("pcba-5basic", 100, BASIC_R)
    out.append((b, dict(smt_joints=200, unique_basic=5)))
    # THT header (+10 SMT resistors)
    b = resistors("pcba-tht", 10, BASIC_R[:1])
    b.parts.append(Part("J1", HEADER[0], HEADER[1], HDR_1X10, b.w / 2, b.h - 10))
    # THT parts pay no feeder fee, so the header is in no unique count; one spare is billed
    out.append((b, dict(smt_joints=20, tht_joints=10, extra_tht_joints=10, unique_basic=1)))
    # double-sided (standard only)
    b = resistors("pcba-double", 50, BASIC_R[:1])
    b.parts += _grid(50, R0603, 9, 9, 10, "bottom", 51, BASIC_R[:1])
    out.append((b, dict(smt_joints=200, unique_basic=1, sides=2)))
    return out


SIZES = sorted(set(probe.SIZE_SWEEP + ["200x150"]), key=lambda s: [float(v) for v in s.split("x")])


def pcb_boards(layers: list[int]) -> list[Board]:
    out = []
    for L in layers:
        for s in SIZES:
            w, h = (float(v) for v in s.split("x"))
            out.append(Board(f"pcb-{L}L-{s}", w, h, L, pour=True))
    return out


def _pcba_plan(items: list[tuple[Board, dict]]) -> str:
    rows = [
        "# Assembly probe plan. Upload <name>.zip, then <name>_bom.csv and <name>_cpl.csv.",
        "# Choose the PCBA type and qty listed. If JLC classifies a part differently",
        "# (basic/extended), fix unique_basic/unique_extended (SMT parts only). Record the assembly",
        "# breakdown only (no components) under `observed`; leave `nan` for anything skipped.",
        "# Standard bills spares too: extra_smt_joints assumes JLC adds 10 of each 0603 part per side.",
        "",
    ]
    for b, facts in items:
        double = facts.get("sides", 1) == 2
        cases = [("standard", 10)] if double else [("economic", 2), ("economic", 10), ("economic", 30), ("standard", 10)]
        for tier, qty in cases:
            spec = {"tier": tier, "qty": qty, **facts}
            if tier == "standard":
                spec["extra_smt_joints"] = 10 * 2 * facts["unique_basic"] * facts.get("sides", 1)
            rows += [
                "[[quote]]",
                f'name = "{b.name} {tier} q{qty}"',
                f'gerber = "pcba/{b.name}.zip"',
                f'date = "{date.today().isoformat()}"',
                'kind = "pcba"',
                "[quote.spec.pcb]",
                f'size = "{b.w:g}x{b.h:g}"',
                f"qty = {max(5, qty)}  # JLC's minimum PCB order is 5; assemble fewer",
                "[quote.spec.pcba]",
                *[f"{k} = {v!r}".replace("'", '"') for k, v in spec.items()],
                "[quote.observed]",
                "total = nan  # assembly total excluding components",
                "setup = nan", "stencil = nan", "smt = nan", "feeder = nan",
                *(["hand_labor = nan", "manual = nan"] if facts.get("tht_joints") else []),
                "",
            ]
    return "\n".join(rows)


def generate(out_dir: Path, layers: list[int], which: str = "all") -> list[Path]:
    written: list[Path] = []
    if which in ("all", "pcb"):
        for b in pcb_boards(layers):
            written += b.write(out_dir / "pcb")
        for L in layers:
            f = out_dir / f"plan-pcb-{L}L.toml"
            f.write_text(probe.pcb_plan(L, gerbers=True))
            written.append(f)
    if which in ("all", "pcba"):
        items = pcba_boards()
        for b, _ in items:
            written += b.write(out_dir / "pcba")
        f = out_dir / "plan-pcba.toml"
        f.write_text(_pcba_plan(items))
        written.append(f)
    return written
