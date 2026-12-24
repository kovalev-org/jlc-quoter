"""Board outlines, which file holds them, and the boards of a panel."""
import math

import pytest

from gerber_text import OUTLINE, board, flash, gerber, line, rect, region, xy  # noqa: F401 (board is a fixture)
from jlcq.detect import detect, pcb_fields


# ---- round and curved outlines

@pytest.mark.parametrize("start", [0, 11.25])
def test_round_outline(board, start):
    a = math.radians(start)
    x, y, r = 60 + 51.5 * math.cos(a), 60 + 51.5 * math.sin(a), 51.5
    circle = f"G75*\nD10*\n{xy(x, y)}D02*\nG03{xy(x, y)}I{round((60 - x) * 1e6)}J{round((60 - y) * 1e6)}D01*\n"
    assert board(gko=gerber(circle, "C,0.1")).fields["size"] == "103x103"


def kicad(tmp_path, *items):
    path = tmp_path / "b.kicad_pcb"
    path.write_text('(kicad_pcb (version 20241229) (layers (0 "F.Cu" signal) (2 "B.Cu" signal))\n' + "\n".join(items) + ")")
    rep = detect([path])
    rep.fields = pcb_fields(rep)
    return rep


def test_curved_design_outlines(tmp_path):
    edge = '(layer "Edge.Cuts"))'
    ends = [f"(gr_line (start 0 {y}) (end {x} {y}) {edge}" for x, y in ((60, 0), (60, 40))]
    left = f"(gr_line (start 0 0) (end 0 40) {edge}"
    curve = f"(gr_curve (pts (xy 60 0) (xy 120 0) (xy 120 40) (xy 60 40)) {edge}"
    assert kicad(tmp_path, *ends, left, curve).fields["size"] == "105x40"
    arc = "(arc (start 60 0) (mid 80 20) (end 60 40))"
    assert kicad(tmp_path, f"(gr_poly (pts (xy 0 0) {arc} (xy 0 40)) {edge}").fields["size"] == "80x40"
    # KiCad 5: centre, first point and angle
    c = math.sqrt(.5) * 20
    old = f"(gr_arc (start 60 20) (end {60 + c} {20 - c}) (angle 90) {edge}"
    assert kicad(tmp_path, *ends, left, old).fields["size"] == "80x40"


# ---- the file that holds the outline

def test_one_outline_file(board):
    outline = lambda w, h: gerber(line(rect(0, 0, w, h)), "C,0.1")
    pour = gerber(region(rect(.3, .3, 59.7, 39.7)), "C,0.1")
    twice = board(gm1=OUTLINE, gtl=pour, gbl=pour)                 # Altium often writes .GKO and .GM1
    assert twice.fields["size"] == "60x40" and not twice.fields.get("edge_plating")
    assert not any("outline" in w for w in twice.warnings)
    rep = board(gko=outline(90, 70), gm1=OUTLINE, gm15=outline(220, 150))
    assert rep.fields["size"] == "60x40"
    assert any("b.gm1 (60x40 mm), ignoring b.gm15 (220x150 mm), b.gko (90x70 mm)" in w for w in rep.warnings)
    rep = board(gm=outline(90, 70), gm3=OUTLINE)
    assert rep.fields["size"] == "60x40"
    rep = board(gm2=gerber(line([(0, 0), (60, 0), (60, 60)]), "C,0.1"))       # a dimension line, not an outline
    assert rep.fields["size"] == "60x40" and any("b.gm2 (60x60 mm)" in w for w in rep.warnings)
    rep = board(gm1=outline(90, 70), gko="%TF.FileFunction,Profile,NP*%\n" + OUTLINE)
    assert rep.fields["size"] == "60x40"


def test_part_bodies_are_not_the_outline(board):
    """Altium's .GM13 and .GM15 hold the parts' bodies and courtyards: closed lines, but not around the board."""
    parts = [(8 + 11 * i, 8 + 8 * j) for i in range(5) for j in range(4)]
    boxes = lambda r: gerber("".join(line(rect(x - r, y - r, x + r, y + r)) for x, y in parts), "C,0.1")
    cu = gerber(flash([(x + d, y) for x, y in parts for d in (-1, 1)]), "R,1X1")
    gap = gerber(line(rect(0, 0, 60, 40)[:-1] + [(0, 1)]), "C,0.1")
    two = gerber(line(rect(0, 0, 29, 40)) + line(rect(31, 0, 60, 40)), "C,0.1")
    for outline, boards in (OUTLINE, None), (gap, None), (two, 2):
        rep = board(gko=outline, gm13=boxes(2), gm15=boxes(3), gtl=cu)
        assert (rep.fields["size"], rep.facts.get("boards_in_file")) == ("60x40", boards)
        assert any("read from b.gko" in w and "b.gm13" in w and "b.gm15" in w for w in rep.warnings)


def test_lines_of_no_length_are_not_boards(board):
    dots = "".join(line([(60, y)] * 5) for y in (10, 20, 30))
    rep = board(gko=gerber(line(rect(0, 0, 60, 40)) + dots, "C,0.1"))
    assert rep.fields["size"] == "60x40" and "designs" not in rep.fields and "boards_in_file" not in rep.facts


def test_missing_outline(board):
    rep = board(gko=None, gtl=gerber(region(rect(1, 1, 9, 9)), "C,0.1"))
    assert "size" not in rep.fields
    assert ["set pcb.size" in w for w in rep.warnings if "outline" in w or "size" in w] == [True]


# ---- panels

def excellon(tools, head="METRIC", fmt=lambda x, y: f"X{x:.3f}Y{y:.3f}"):
    """tools: (lines before the tool, its diameter, holes)."""
    defs = "".join(f"{pre}T{i + 1}C{d}\n" for i, (pre, d, _) in enumerate(tools))
    body = "".join(f"T{i + 1}\n" + "".join(fmt(*h) + "\n" for h in holes) for i, (*_, holes) in enumerate(tools))
    return f"M48\n{head}\n{defs}%\nG90\nG05\n{body}M30\n"


def x2(function, text):
    return text.replace("M48\n", f"M48\n; #@! TF.FileFunction,{function}\n")


def bites(x, y):
    """Mouse bites across the 5 mm wide tab at (x, y)."""
    return [(x, y + .8 * i) for i in range(-3, 4)]


def strip(widths, h, gap=2):
    """Boards in a row; a tab with mouse bites joins each pair."""
    up, down, holes, x = [], [], [], 0
    for w in widths[:-1]:
        x += w
        for side, y in ((up, 0), (down, h)):
            mid = h / 2 + (-2.5 if y == 0 else 2.5)
            side += [(x, y), (x, mid), (x + gap, mid), (x + gap, y)]
        holes += bites(x + gap / 2, h / 2)
        x += gap
    x += widths[-1]
    return line([(0, 0), *up, (x, 0), (x, h), *down[::-1], (0, h), (0, 0)]), holes


def framed(nx, ny, w, h):
    """Boards in a frame of 3 mm bars, each held by a tab on its left and right."""
    dx, dy = w + 7, h + 7
    body, holes = line(rect(0, 0, nx * dx + 3, ny * dy + 3)), []
    for x, y in ((5 + i * dx, 5 + j * dy) for i in range(nx) for j in range(ny)):
        for edge, out, tab in ((y, y - 2, y + h / 2 - 2.5), (y + h, y + h + 2, y + h / 2 + 2.5)):
            body += line([(x - 2, tab), (x - 2, out), (x + w + 2, out), (x + w + 2, tab), (x + w, tab), (x + w, edge),
                          (x, edge), (x, tab), (x - 2, tab)])
        holes += bites(x - 1, y + h / 2) + bites(x + w + 1, y + h / 2)
    return body, holes


def railed(w, h):
    """One board between two 5 mm rails, each joined by a tab."""
    a, b, top = w / 2 - 2.5, w / 2 + 2.5, h + 14
    side = [(w, 0), (w, 5), (b, 5), (b, 7), (w, 7), (w, h + 7), (b, h + 7), (b, h + 9), (w, h + 9), (w, top)]
    body = line([(0, 0), *side, *[(a if x == b else 0, y) for x, y in side[::-1]]])
    return body, [(w / 2 + .8 * i, y) for i in range(-3, 4) for y in (6, h + 8)]


# an L-shaped board with a smaller board in its corner, joined by a tab
CORNER = (line([(0, 0), (80, 0), (80, 20), (50, 20), (50, 25), (75, 25), (75, 55), (25, 55), (25, 25), (45, 25), (45, 20),
                (20, 20), (20, 60), (0, 60), (0, 0)]), [(47.5 + .8 * i, y) for i in range(-3, 4) for y in (20.6, 24.4)])


@pytest.mark.parametrize("panel, pads, boards, designs", [
    (strip([40, 40, 40], 40), [], 3, 1),
    (strip([33.3, 33.3, 33.3], 30), [], 3, 1),
    (strip([40, 50], 40), [], 2, 2),
    (strip([30, 50, 30], 50), [], 3, 2),
    (strip([9] * 6, 30), [(4.5 + 11 * i, 10) for i in range(6)], 6, 1),
    (strip([9] * 6, 30), [], None, None),                          # without parts they could be rails
    (framed(1, 1, 40, 30), [], None, None),                        # one board with rails is no panel
    (railed(60, 40), [(5, 2.5), (55, 2.5), (5, 51.5), (30, 27)], None, None),            # paste on the rails' fiducials
    (CORNER, [(10, 10), (10, 50), (50, 40)], 2, 2),
    (framed(2, 2, 40, 30), [], 4, 1),
    (framed(2, 5, 30, 8), [(20 + 37 * i, 9 + 15 * j) for i in range(2) for j in range(5)], 10, 1),
    (framed(8, 8, 12, 12), [], 64, 1)],
    ids=["three", "odd-size", "two-sizes", "two-sizes-of-three", "narrow", "narrow-bare", "one-framed", "one-railed",
         "corner", "framed", "narrow-framed", "small-framed"])
def test_tab_panels(board, panel, pads, boards, designs):
    body, holes = panel
    paste = gerber(flash(pads), "R,1X1")
    drl = x2("NonPlated,1,2,NPTH", excellon([("", 0.5, holes)]))
    f = board(gko=gerber(body, "C,0.1"), gtl=paste, gts=paste, gtp=paste, drl=drl).fields
    assert (f.get("panel"), f.get("panel_x"), f.get("designs", 1)) == (boards and "customer", boards, designs or 1)


def test_narrow_boards_without_paste_files(board):
    body, holes = strip([9] * 6, 30)
    files = dict(gko=gerber(body, "C,0.1"), drl=x2("NonPlated,1,2,NPTH", excellon([("", 0.5, holes)])))
    rep = board(**files)
    assert "panel" not in rep.fields and any("6 pieces" in w and "set pcb.panel" in w for w in rep.warnings)
    rep = board(**files, txt=excellon([("", 0.3, [(4.5 + 11 * i, 10) for i in range(6)])]))            # a via on each
    assert rep.fields["panel_x"] == 6 and not rep.warnings


@pytest.mark.parametrize("w, h, designs", [(50, 30, 1), (30, 50, 1), (30.04, 50, 1), (50, 40, 2)])
def test_turned_copy_is_the_same_design(board, w, h, designs):
    two = gerber(line(rect(0, 0, 50, 30)) + line(rect(60, 0, 60 + w, h)), "C,0.1")
    rep = board(gko=two)
    assert rep.fields["designs"] == designs
    assert any("set pcb.panel / pcb.designs" in w and "else as 2 designs" in w for w in rep.warnings)
