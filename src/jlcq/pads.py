"""Count each part's solder pads from the design file or the gerbers.

From a KiCad board (`.kicad_pcb`, any version since 5): every footprint's pads, read directly.
Copper pads only: no mounting holes (np_thru_hole) and no paste-only aperture pads.

From gerbers:

KiCad (6+) and other X2 writers tag every pad on the copper layers with its part and pin
(`%TO.P,U1,7*%` or `G04 #@! TO.P,U1,7*`). That gives the pads JLC bills per placement, read from
the board itself instead of guessed from a package name. [measured: matches JLC's componentPad on
162 of 164 part types across 4 boards]

Counting rules:
  - pads at the same spot count once: a USB-C receptacle's paired pins (A1/B12) share a pad, and a
    through-hole pad shows on every copper layer
  - pieces of one pin that sit close together count once: a thermal pad split into a grid of paste
    windows or via pads (QFN-56 + EP = 57, not 65)
  - pads of one pin that are apart count separately: a connector's four shield tabs are 4 pads
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from pathlib import Path

from .gerbers import _read_files, parse_gerber

MERGE_MM = 1.6           # same-pin pads closer than this are pieces of one pad


def _pads_in(text: str) -> dict[str, list[tuple[str, float, float]]]:
    """{ref: [(pin, x_mm, y_mm), ...]} for one gerber file."""
    out: dict[str, list[tuple[str, float, float]]] = defaultdict(list)
    for s in parse_gerber(text):
        if s.pin is not None and s.kind in ("flash", "region"):
            out[s.ref].append((s.pin, s.x, s.y))
    return out


def _count(pads: list[tuple[str, float, float]]) -> int:
    # one node per distinct spot; join spots that share a position or are close pieces of one pin
    spots: dict[tuple[float, float], set[str]] = defaultdict(set)
    for pin, x, y in pads:
        spots[(round(x, 2), round(y, 2))].add(pin)
    keys = list(spots)
    parent = list(range(len(keys)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(keys)):
        for j in range(i + 1, len(keys)):
            (xi, yi), (xj, yj) = keys[i], keys[j]
            if spots[keys[i]] & spots[keys[j]] - {""} and (xi - xj) ** 2 + (yi - yj) ** 2 < MERGE_MM ** 2:
                parent[find(i)] = find(j)
    return len({find(i) for i in range(len(keys))})


def _sexpr(text: str) -> list:
    """Parse an S-expression file into nested lists of strings."""
    tok = re.compile(r'\s*(?:(\()|(\))|"((?:[^"\\]|\\.)*)"|([^\s()"]+))')
    stack: list[list] = [[]]
    pos, n = 0, len(text)
    while pos < n:
        m = tok.match(text, pos)
        if not m or m.end() == pos:
            break
        pos = m.end()
        if m[1]:
            stack.append([])
        elif m[2]:
            done = stack.pop()
            stack[-1].append(done)
        elif m[3] is not None:
            stack[-1].append(m[3].replace('\\"', '"'))
        elif m[4] is not None:
            stack[-1].append(m[4])
    return stack[0]


def count_pads_kicad(path: str | Path) -> dict[str, int]:
    """{reference: solder pads} from a .kicad_pcb file."""
    root = _sexpr(Path(path).read_text(errors="replace"))
    board = root[0] if root and isinstance(root[0], list) else root
    out: dict[str, int] = {}
    for fp in board:
        if not (isinstance(fp, list) and fp and fp[0] in ("footprint", "module")):
            continue
        ref = ""
        pads: list[tuple[str, float, float]] = []
        for node in fp:
            if not isinstance(node, list) or not node:
                continue
            if node[0] == "property" and len(node) > 2 and node[1] == "Reference":
                ref = node[2]
            elif node[0] == "fp_text" and len(node) > 2 and node[1] == "reference":
                ref = node[2]
            elif node[0] == "pad" and len(node) > 2:
                if node[2] not in ("smd", "thru_hole"):
                    continue                    # np_thru_hole: a mounting hole; connect: no solder
                layers = next((x[1:] for x in node if isinstance(x, list) and x and x[0] == "layers"), [])
                if not any(l.endswith(".Cu") for l in layers):
                    continue                    # paste-only aperture pad (split thermal-pad paste)
                at = next((x for x in node if isinstance(x, list) and x and x[0] == "at"), ["at", "0", "0"])
                pads.append((node[1], float(at[1]), float(at[2])))
        if ref and pads:
            out[ref] = _count(pads)
    return out


def count_pads(path: str | Path, boards: int = 1, apart: float = 0.0) -> dict[str, int]:
    """{reference: solder pads} from a .kicad_pcb file, or a gerber zip or folder. Empty if the
    gerbers carry no pad attributes (older or non-X2 exports). `boards` is the number of boards on
    a panel: gerbers show a reference once per board, and it is counted on one of them. A part with all
    its pads within `apart` mm is on one board only."""
    if str(path).endswith(".kicad_pcb"):
        return count_pads_kicad(path)
    best: dict[str, int] = {}
    for name, text in _read_files(path):
        if "TO.P," not in text or re.search(r"\.(drl|xln|exc)$", name, re.I):
            continue
        # copper layers only: paste splits pads, mask merges them. A board may be called "facemask", so with a file
        # function only KiCad's layer names (F_Paste) count
        function = re.search(r"TF\.FileFunction,(\w+)", text)
        other = r"\b[FB][._](mask|paste|silk)" if function else r"mask|paste|silk"
        if (function and function[1] != "Copper") or re.search(other, Path(name).name, re.I):
            continue
        for ref, pads in _pads_in(text).items():
            n = _count(pads)
            spots = Counter(pin for pin, *_ in {(pin, round(x, 2), round(y, 2)) for pin, x, y in pads})
            _, xs, ys = zip(*pads)
            if max(max(xs) - min(xs), max(ys) - min(ys)) >= apart and all(k % boards == 0 for k in (n, *spots.values())):
                n //= boards
            best[ref] = max(best.get(ref, 0), n)
    return best
