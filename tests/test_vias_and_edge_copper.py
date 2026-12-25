"""Vias in pads, and options read from copper, holes and the stackup."""
import json

import pytest

from gerber_text import board, flash, gerber, rect, region  # noqa: F401 (board is a fixture)
from jlcq.detect import detect, pcb_fields
from jlcq.jobs import replace_unsold


def excellon(tools, head="METRIC", fmt=lambda x, y: f"X{x:.3f}Y{y:.3f}"):
    """tools: (lines before the tool, its diameter, holes)."""
    defs = "".join(f"{pre}T{i + 1}C{d}\n" for i, (pre, d, _) in enumerate(tools))
    body = "".join(f"T{i + 1}\n" + "".join(fmt(*h) + "\n" for h in holes) for i, (*_, holes) in enumerate(tools))
    return f"M48\n{head}\n{defs}%\nG90\nG05\n{body}M30\n"


def kicad(tmp_path, *items):
    path = tmp_path / "b.kicad_pcb"
    path.write_text('(kicad_pcb (version 20241229) (layers (0 "F.Cu" signal) (2 "B.Cu" signal))\n' + "\n".join(items) + ")")
    rep = detect([path])
    rep.fields = pcb_fields(rep)
    return rep


# ---- vias in pads: the pad's real shape

RING = "%AMRing*1,1,$1,0,0*1,0,$2,0,0*%\n"
TURN = "%AMTurn*21,1,$1,$2,0,0,$3*%\n"
SHIFT = "%AMShift*21,1,2,2,3,0,0*%\n"


@pytest.mark.parametrize("aperture, vias, inside", [
    ("Ring,9.2X6.8", [(31, 20), (33.9, 23.9), (26, 20)], 1),      # in its hole, in a corner of its square, on copper
    ("C,3X1", [(30.2, 20), (31, 20)], 1),                         # the same with a standard aperture
    ("O,6X2", [(32.4, 20), (32.9, 20.9)], 1),
    ("P,4X3", [(31, 20), (28.5, 20)], 1),                         # a triangle pointing to +x
    ("Turn,3X0.6X0", [(31.2, 20)], 1),
    ("Turn,3X0.6X90", [(31.2, 20)], 0),
    ("Turn,3X0.6X90", [(30, 21.2)], 1),
    ("Shift", [(33.5, 20), (30, 20)], 1)])                          # drawn 3 mm beside its flash point
def test_via_in_real_pad_shape(board, aperture, vias, inside):
    pad = gerber(flash([(30, 20)]), aperture, macros=RING + TURN + SHIFT)
    rep = board(gtl=pad, gts=pad, gtp=pad, drl=excellon([("", 0.3, vias)]))
    assert rep.facts["via_in_pad"] == inside
    assert any("inside SMD pads" in w for w in rep.warnings) == bool(inside)


def test_hole_in_a_pad_drawn_off_centre(board):
    pad = gerber(flash([(30, 20)]), "Off", macros="%AMOff*21,1,3,1,1,0,0*%\n")
    rep = board(gtl=pad, gbl=pad, gts=pad, gbs=pad, drl=excellon([("", 0.4, [(30, 20)])]))
    assert not rep.facts["via_in_pad"] and "vias" not in rep.facts       # the pad's own hole


def test_pour_is_not_a_pad(board):
    pads, vias = [(29, 20), (31, 20)], [(5 * i, 8) for i in range(1, 11)]
    paste = gerber(flash(pads), "R,1X1")
    cu = gerber(region(rect(1, 1, 59, 39)) + flash(pads) + flash(vias, 11), "R,1X1", "C,0.6")
    assert board(gtl=cu, gts=paste, gtp=paste, drl=excellon([("", 0.3, vias)])).facts["via_in_pad"] == 0
    ell = gerber(region([(20, 10), (30, 10), (30, 12), (22, 12), (22, 20), (20, 20), (20, 10)]))
    rep = board(gtl=ell, gts=ell, gtp=ell, drl=excellon([("", 0.3, [(21, 18), (28, 18)])]))
    assert rep.facts["via_in_pad"] == 1                            # an L-shaped pad, one via beside its corner


def test_via_rings_with_an_inch_drill_file(board):
    vias = [(5 + 1.2345 * i, 5 + .7123 * i) for i in range(40)]
    rings, holes = gerber(flash(vias), "C,0.6"), gerber(flash(vias), "C,0.7")
    drl = excellon([("", 0.0118, vias)], "INCH", lambda x, y: f"X{x / 25.4:.4f}Y{y / 25.4:.4f}")
    rep = board(gtl=rings, gbl=rings, gts=holes, gbs=holes, drl=drl)
    assert (rep.facts["vias"], rep.facts["via_in_pad"], rep.fields["via_covering"]) == (40, 0, "untented")


def test_design_pad_angle_is_absolute(tmp_path):
    pcb = lambda angle, *via: kicad(tmp_path, f"""(footprint "T" (layer "F.Cu") (at 30 20 270)
        (pad "1" smd rect (at 0 0{angle}) (size 3 0.6) (layers "F.Cu" "F.Mask" "F.Paste")))
        (via (at {via[0]} {via[1]}) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu"))""").facts["via_in_pad"]
    assert pcb("", 31.2, 20) == 1 and pcb("", 30, 21.2) == 0       # KiCad leaves out an angle of 0
    assert pcb(" 270", 31.2, 20) == 0 and pcb(" 270", 30, 21.2) == 1


# ---- edge plating and gold fingers

@pytest.mark.parametrize("copper, plated", [
    (flash([(80 + 3 * i, 60) for i in range(4)]), None),                                  # parts parked beside the board
    ("".join(region(rect(5 * i, -7, 5 * i + 3, -5)) for i in range(8)), None),            # a layer label below it
    (region(rect(1, .5, 60.5, 39.5)), True)], ids=["parked", "label", "across"])          # a pour across one edge
def test_edge_plating(board, copper, plated):
    assert board(gtl=gerber(copper, "R,1X0.6")).fields.get("edge_plating") == plated


@pytest.mark.parametrize("draw", ["flash", "region"])
@pytest.mark.parametrize("w", [1.5, 0.35])
def test_gold_fingers_past_the_edge(board, draw, w):
    xs = [10 + 2.54 * i for i in range(8)]
    pads = flash([(x, 2.4) for x in xs]) if draw == "flash" else \
        "".join(region(rect(x - w / 2, -.2, x + w / 2, 5)) for x in xs)
    cu = gerber(pads, f"R,{w}X5.2")
    f = board(gtl=cu, gts=cu).fields
    assert f.get("gold_fingers") and not f.get("edge_plating")


def test_gold_fingers_of_a_design(tmp_path):
    edge = [f'(gr_line (start {a} {b}) (end {c} {d}) (layer "Edge.Cuts"))'
            for (a, b), (c, d) in zip(rect(0, 0, 60, 40), rect(0, 0, 60, 40)[1:])]
    pads = [f'(pad "{i}" connect rect (at {2.54 * i} 0) (size 1.5 5) (layers "F.Cu" "F.Mask"))' for i in range(8)]
    rep = kicad(tmp_path, *edge, f'(footprint "J" (layer "F.Cu") (at 10 37.4) {" ".join(pads)})')
    assert rep.fields.get("gold_fingers")


# ---- small plated holes in footprints

@pytest.mark.parametrize("hole, ring, tier", [(0.2, 0.5, "0.2"), (0.25, 0.3, "0.2"), (0.3, 0.6, "0.3")])
def test_small_pad_holes_set_the_via_tier(board, tmp_path, hole, ring, tier):
    pad = f'(pad "1" thru_hole circle (at 0 0) (size {ring} {ring}) (drill {hole}) (layers "*.Cu" "*.Mask"))'
    assert kicad(tmp_path, f'(footprint "U" (layer "F.Cu") (at 30 20) {pad})').fields["min_via"] == tier
    cu = gerber(flash([(30, 20)]), f"C,{ring}")
    with_x2 = excellon([("; #@! TA.AperFunction,Plated,PTH,ComponentDrill\n", hole, [(30, 20)])])
    for drl in with_x2, excellon([("", hole, [(30, 20)])]):
        assert board(gtl=cu, gbl=cu, drl=drl).fields["min_via"] == tier


# ---- the stackup

def stackup(tmp_path, finish="ENIG", thickness=1.6, material="FR4"):
    return kicad(tmp_path, f"""(general (thickness {thickness})) (setup (stackup (layer "dielectric 1" (type "core")
        (thickness 1.5) (material "{material}")) (copper_finish "{finish}")))""")


def test_unmatched_stackup_values(board, tmp_path, p):
    """What JLC doesn't sell stays as the files say it, and leaves the board without a price"""
    def unsold(fields):
        return {k: why.split(". Choose")[0] for k, why in replace_unsold(dict(fields), p)[1].items()}
    for finish in ("Immersion silver", "Immersion tin", "Hard gold", "ENEPIG"):
        assert unsold(stackup(tmp_path, finish=finish).fields) == {"finish": f"JLC has no finish {finish}"}
    assert unsold(stackup(tmp_path, thickness=3.2).fields) == {"thickness": "JLC has no thickness 3.2"}
    assert unsold(stackup(tmp_path, thickness=0.11, material="Polyimide").fields) == {}         # refused as a flexible board
    for name in ("Al", "Ceramic", "Polyolefin"):
        assert stackup(tmp_path, material=name).fields["base_material"] != "fr4"        # so it gets no price
    for kw in (dict(finish="None"), dict(finish="HAL lead-free"), dict(thickness=1.61), dict(thickness=1.5),
               dict(material="FR408-HR"), dict(material="7628"), dict(material="IS400")):
        assert not unsold(stackup(tmp_path, **kw).fields), kw
    job = '{"GeneralSpecs": {"Finish": "Immersion silver", "BoardThickness": 2.4}}'
    assert list(unsold(board({"b.gbrjob": job}).fields)) == ["thickness", "finish"]


def test_outer_copper_of_the_job_file(board):
    def copper(*names):
        stack = [{"Type": "Copper", "Name": n, "Thickness": 0.035 if n[0] in "TB" else 0.0175} for n in names]
        spec = board({"b.gbrjob": json.dumps({"MaterialStackup": stack})}).fields
        return spec["outer_copper_oz"], spec.get("inner_copper_oz")
    assert copper("Top Layer", "Bottom Layer") == (1, None)
    assert copper("Top Layer", "L2", "L3", "Bottom Layer") == (1, 0.5)
