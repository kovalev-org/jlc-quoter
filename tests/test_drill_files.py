"""Drill files as KiCad, Altium and EasyEDA write them."""
import re

import pytest

from gerber_text import board, flash, gerber, line  # noqa: F401 (board is a fixture)
from jlcq.detect import detect, pcb_fields
from jlcq.gerber import Board
from jlcq.gerbers import parse_excellon

VIAS = [(10 + 3 * i, 20) for i in range(5)]
PINS = [(10, 30), (20, 30)]


def excellon(tools, head="METRIC", fmt=lambda x, y: f"X{x:.3f}Y{y:.3f}"):
    """tools: (lines before the tool, its diameter, holes)."""
    defs = "".join(f"{pre}T{i + 1}C{d}\n" for i, (pre, d, _) in enumerate(tools))
    body = "".join(f"T{i + 1}\n" + "".join(fmt(*h) + "\n" for h in holes) for i, (*_, holes) in enumerate(tools))
    return f"M48\n{head}\n{defs}%\nG90\nG05\n{body}M30\n"


def x2(function, text):
    return text.replace("M48\n", f"M48\n; #@! TF.FileFunction,{function}\n")


def drill_facts(rep):
    return rep.fields["min_via"], rep.facts.get("vias"), rep.facts["holes"], rep.fields["base_material"]


def test_kicad_drill_formats(board):
    fn = "; #@! TA.AperFunction,{}\n".format
    pth = [(fn("Plated,PTH,ViaDrill"), 0.2, VIAS), (fn("Plated,PTH,ComponentDrill"), 1.0, PINS)]
    npth = [(fn("NonPlated,NPTH,ComponentDrill"), 3.2, [(50, 5)])]
    split = board(drl=x2("Plated,1,2,PTH", excellon(pth)), xln=x2("NonPlated,1,2,NPTH", excellon(npth)))
    merged = board(drl=x2("MixedPlating,1,2", excellon(pth + npth)))
    as_gerber = "%TF.FileFunction,Plated,1,2,PTH,Drill*%\n" + gerber(
        flash(VIAS) + flash(PINS, 11) + line([(30, 30), (32, 30)], 11), "C,0.2", "C,1").replace(
        "%ADD10", "%TA.AperFunction,ViaDrill*%\n%ADD10").replace("%ADD11", "%TA.AperFunction,ComponentDrill*%\n%ADD11")
    gbr = board({"b-PTH-drl.gbr": as_gerber})
    assert drill_facts(split) == drill_facts(merged) == drill_facts(gbr) == ("0.2", 5, 8, "fr4")
    assert not any("drill" in w.lower() for r in (split, merged, gbr) for w in r.warnings)


@pytest.mark.parametrize("comment", ["", "G04 " + "x" * 21000 + "*\n"], ids=["", "long-comment"])
def test_gerber_drill_drawing_is_not_a_drill_file(board, comment):
    rep = board({"Gerber_DrillDrawingLayer.GDD": comment + gerber(flash(VIAS), "C,1.5")}, drl=excellon([("", 0.3, VIAS)]))
    assert drill_facts(rep) == ("0.3", 5, 5, "fr4")


def test_excellon_number_formats():
    def first(head, line):
        h, = parse_excellon(f"M48\n{head}\nT1C0.3\n%\nT1\n{line}\nM30\n")[0]
        return round(h.x, 3), round(h.y, 3)
    assert first(";FILE_FORMAT=2:5\nINCH,LZ", "X0006299Y0011614") == (1.6, 2.95)       # Altium
    assert first(";FILE_FORMAT=2:5\nINCH,TZ", "X6299Y11614") == (1.6, 2.95)
    assert first(";FILE_FORMAT=4:4\nMETRIC,LZ", "X00123400Y002") == (12.34, 20)
    assert first("; FORMAT={2:4/ absolute / inch / suppress leading zeros}\nINCH,TZ", "X630Y1161") == (1.6, 2.949)
    assert first("METRIC,TZ,0000.00", "X1234Y200") == (12.34, 2)
    assert first("METRIC,LZ", "X01234Y02") == (12.34, 20)


def test_altium_unplated_section(board):
    notches = [(0, 10), (0, 20), (0, 30)]
    tools = [(";TYPE=PLATED\n", 0.3, VIAS), (";TYPE=NON_PLATED\n", 2.0, notches), ("", 0.5, PINS)]
    rep = board(txt=excellon(tools, ";FILE_FORMAT=4:4\nMETRIC,LZ"))
    assert drill_facts(rep) == ("0.3", 5, 10, "fr4") and not rep.fields.get("castellated")


def test_drill_file_without_tool_sizes(board):
    rep = board(drl=re.sub(r"T1C.*\n", "", excellon([("", 0.3, VIAS)])))
    assert any("b.drl: no tool sizes" in w and "set pcb.min_via" in w for w in rep.warnings)
    assert not board(drl=excellon([])).warnings                             # KiCad writes empty files too


@pytest.mark.parametrize("name", ["b.drl", "b-2025-12.drl", "ctrl_1_2.drl", "sensor-1-2.txt", "drill_1_16.xln"])
def test_numbers_in_drill_file_names(board, name):
    rep = board({name: excellon([("", 0.2, VIAS)])})
    assert drill_facts(rep) == ("0.2", 5, 5, "fr4") and not rep.warnings


@pytest.mark.parametrize("drl", [{"b-1-2.drl": ""}, {"b_2_3.txt": ""}, {"b-blind.drl": ""},
                                 {"b.drl": "Plated,1,2,PTH"}, {"b.drl": "Plated,1,4,Blind"}], ids=str)
def test_blind_vias_on_four_layers(board, drl):
    (name, function), = drl.items()
    text = excellon([("", 0.2, VIAS)])
    rep = board({name: x2(function, text) if function else text}, g1=gerber("", "C,0.1"), g2=gerber("", "C,0.1"))
    assert rep.fields["base_material"] == "hdi"


@pytest.mark.parametrize("layers", [1, 2, 4, 6])
def test_probe_boards_are_plain_boards(tmp_path, layers):
    path, = Board("probe", 60, 40, layers).write(tmp_path)
    rep = detect([path])
    assert {k: pcb_fields(rep)[k] for k in ("size", "layers", "base_material")} == dict(
        size="60x40", layers=layers, base_material="fr4")
    assert not any("HDI" in w for w in rep.warnings)
