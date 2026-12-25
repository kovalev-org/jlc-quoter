"""What a report quotes: ordered quantities, options JLC lacks and saved warnings."""
import json
import tomllib
from base64 import b64encode
from pathlib import Path

import pytest

from jlcq.cli import NO_PRICE
from jlcq.jobs import _job_quotes
from jlcq.reports import analyze, reprice, snapshot_data

DATA = Path(__file__).parent / "data"


def test_report_total_equals_quote(tmp_path, run):
    board, bom = DATA / "plain2-gerbers.zip", tmp_path / "bom.csv"
    bom.write_text('part,designator,type,joints,unit_price\nC1,"R1,R2",basic,2,0.01\nC2,U1,extended,8,1.5\n')
    for qty in (3, 55, 60, 100):
        out = run("quote", board, "--bom", bom, "--offline", "-q", qty)
        report = json.loads(run("report", board, "--bom", bom, "-q", qty, "-o", tmp_path / "r.html"))
        assert f"ORDER TOTAL (excl. shipping/tax) {report['total']:.2f}" in out
        assert report["count"] == qty
        assert any("fixed quantities" in w for w in report["warnings"]) == (qty != 100)


def test_assembly_order_rounds_up_to_sold_quantity(ws, order):
    data = order
    data["pcb"].update(qty=60, panel="jlc", panel_x=2)
    q = ws.calculate(data)
    pcba = {**data["pcba"], "tier": q["tier"], "parts_cost": 3.65 * 120}
    _, pcb, aq, _ = _job_quotes(dict(pcb=dict(data["pcb"], qty=75, auto_confirm_file=False, flying_probe=True),
                                     pcba=dict(pcba, qty=120)), ws.root, ws.params, None, ws.db)
    assert q["total"] == round(pcb.total + aq.total, 2) and q["count"] == 120
    assert any("covers 150 for 120" in w for w in q["warnings"])
    assert ws.calculate(dict(data, enabled=False))["count"] == 120


@pytest.fixture
def unsold():
    """A board with colours, a copper weight and a TG that JLC doesn't sell"""
    board = (DATA / "feat4.kicad_pcb").read_text()
    for old, new in (("(via blind", "(via"), ("(via micro", "(via"), ('"F.Cu" "In1.Cu"', '"F.Cu" "B.Cu"'),
                     ('(color "Black")', '(color "#2D3E50FF")'), ('(color "White")', '(color "Yellow")'),
                     ("(thickness 0.035)", "(thickness 0.105)"), ('(material "FR4")', '(material "FR4 TG130")')):
        assert old in board
        board = board.replace(old, new)
    return board.encode()


def test_detected_values_jlc_lacks(ws, run, unsold):
    q = analyze(ws, dict(files={"design": b64encode(unsold)}))
    assert not any(w.startswith("Defaults for missing fields") for w in q["warnings"])
    for key, value, default in (("color", "#2d3e50ff", "green"), ("silk_color", "yellow", "white"),
                                ("inner_copper_oz", 3.5, 0.5), ("material", "tg130", "tg135")):
        assert q["settings"][key] == default and q["sources"][key] == "Assumed"
        assert any(w.startswith(f"JLC has no {key.replace('_', ' ')} {value}") for w in q["warnings"])
    # Another colour is a guess that the note tells of. With another copper or laminate it wouldn't be the same board
    assert (q["status"], q["price"], list(q["unsold"])) == ("refused", None, ["inner_copper_oz", "material"])
    offered = {s["key"]: [o["value"] for o in s["options"]] for s in q["switches"]}
    assert "tg135" in offered["material"] and 0.5 in offered["inner_copper_oz"] and "green" not in offered["color"]
    q = reprice(ws, {"color": "black", "material": "tg135"})
    assert q["status"] == "refused" and list(q["unsold"]) == ["inner_copper_oz"]
    assert any(w.startswith("JLC has no color") and w.endswith("until you choose the option you will order.") for w in q["warnings"])
    q = reprice(ws, {"material": "tg135", "inner_copper_oz": 0.5})
    assert q["status"] == "estimated" and q["price"] == q["total"]
    # Without inner layers there is no inner copper. The way back stays open, but not as a price
    q = reprice(ws, {"material": "tg135", "layers": 2, "backdrill": False, "press_fit": False})
    offered = {s["key"]: {o["value"]: o["price"] for o in s["options"]} for s in q["switches"]}
    assert q["status"] == "estimated" and "inner_copper_oz" not in offered
    assert offered["layers"] == {4: None, 6: None} and all(offered["finish"].values())
    with pytest.raises(ValueError, match="Unsupported color"):
        ws.calculate(dict(ws.baseline, pcb=dict(q["settings"], color="#2d3e50ff")))


def test_the_command_line_treats_them_the_same_way(ws, run, unsold):
    board = ws.root / "b.kicad_pcb"
    board.write_bytes(unsold)
    spec, pq, *_ = _job_quotes({"pcb": {"design": board.name}}, ws.root, ws.params, None)
    assert (spec.color, spec.silk_color, spec.inner_copper_oz, spec.material) == ("green", "white", 0.5, "tg135")
    assert sum(w.startswith("JLC has no ") for w in pq.warnings) == 4 and list(pq.refused) == ["inner_copper_oz", "material"]
    out = run("detect", board, "-q", 5, code=NO_PRICE)
    assert "! JLC has no material tg130. Choose" in out and "PARTIAL TOTAL" in out
    pcb = tomllib.loads(out[out.index("[pcb]"):out.index("== PCB")])["pcb"]
    assert (pcb["material"], pcb["inner_copper_oz"], pcb["color"]) == ("tg130", 3.5, "green")
    assert _job_quotes({"pcb": pcb}, ws.root, ws.params, None)[1].price is None         # as refused as the board itself
    job = {"pcb": {"design": board.name, "material": "tg135", "inner_copper_oz": 1}}
    assert _job_quotes(job, ws.root, ws.params, None)[1].price


def test_saved_report_of_a_refused_board(ws, unsold):
    saved = snapshot_data(ws, analyze(ws, dict(files={"design": b64encode(unsold.replace(b"(thickness 0.105)", b"(thickness 0.035)"))})))
    results = {(s["key"], s["value"]): s["result"] for s in saved["simulations"]}
    assert saved["price"] is None and results["material", "tg135"]["price"] == saved["total"]
    assert results["material", "tg150"]["status"] == "estimated" and results["qty", 10]["status"] == "refused"


def test_saved_report_keeps_design_warnings(ws):
    board = DATA / "feat4-gerbers.zip"
    q = analyze(ws, dict(files={"gerbers": b64encode(board.read_bytes())}))
    assert ws.metadata["warnings"]
    for saved in snapshot_data(ws, q)["simulations"]:
        assert set(ws.metadata["warnings"]) <= set(saved["result"]["warnings"])
