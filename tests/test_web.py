"""Local visualizer pricing and production-file boundaries."""
from base64 import b64encode
from pathlib import Path

import pytest

from jlcq import params
from jlcq.cli import _job_quotes
from jlcq.web import Workspace


@pytest.fixture
def ws(tmp_path):
    return Workspace(tmp_path, params.plain(params.load()))


def order(ws):
    return dict(pcb=dict(ws.schema["pcb"], layers=4, width_mm=80, height_mm=60, finish="enig", qty=10),
                pcba=dict(ws.schema["pcba"], **ws.schema["sample"], parts_cost=3.65), enabled=True)


def test_manual_cost_and_price_breaks(ws):
    data = order(ws)
    q = ws.quote(data)
    assert q["total"] == 94.63 and q["tier"] == "economic"
    data["pcb"]["qty"] = 25
    more = ws.quote(data)
    assert q["breaks"][25] == more["total"]
    assert next(line["amount"] for line in more["pcba"]["lines"] if line["key"] == "parts") == 91.25
    data["enabled"] = False
    assert ws.quote(data)["pcba"] is None


def test_full_order_impact_includes_tier_changes(ws):
    data = order(ws)
    current = ws.quote(data)
    thickness = {r["value"]: r for r in ws.alternatives(dict(data, key="thickness"))}
    assert (thickness[1.6]["tier"], thickness[0.8]["tier"]) == ("economic", "standard")
    variants = {r["value"]: r for r in ws.alternatives(dict(data, key="finish"))}
    assert variants["hasl_leaded"]["tier"] == "economic"
    assert variants["enig"]["total"] == current["total"]
    assert current["impact"]["finish"] == round(current["total"] - variants["hasl_leaded"]["total"], 2)


def test_file_quote_uses_same_engine(ws):
    board = Path(__file__).parent / "data/plain2-gerbers.zip"
    upload = ws.upload(dict(gerbers=b64encode(board.read_bytes()),
                            bom=b64encode(b"part,designator,type,joints,unit_price\nchip,U1,basic,8,1.5\n"),
                            cpl=b64encode(b"Designator,Layer,Mid X,Mid Y\nU1,Top,2,2\n")))
    data = order(ws)
    data["pcb"] = {**ws.schema["pcb"], **upload["pcb"]}
    q = ws.quote(data)
    _, pcb, pcba, stats = _job_quotes({"pcba": ws.files}, ws.root, ws.params, None, ws.db)
    assert q["total"] == round(pcb.total + pcba.total, 2)
    assert q["parts"][0]["buy"] == stats.lines[0].buy == 5
    assert q["parts"][0]["cost"] == 7.5


def test_uncached_parts_are_partial(ws):
    ws.upload({"bom": b64encode(b"part,qty\nuncached,2\n")})
    q = ws.quote(order(ws))
    assert q["incomplete"] and all(v is None for v in q["breaks"].values())


def test_only_accept_modeled_fields(ws):
    data = order(ws)
    data["pcba"]["bom"] = "/etc/passwd"
    with pytest.raises(ValueError, match="Unknown field"):
        ws.quote(data)
    with pytest.raises(ValueError, match="BOM"):
        ws.upload({"cpl": b64encode(b"Ref,Side\nR1,Top")})


def test_agent_report_reads_design_and_escapes_html(ws):
    from jlcq.reports import analyze, standalone
    board = Path(__file__).parent / "data/feat4-gerbers.zip"
    q = analyze(ws, dict(name="</script><tag>", files={"gerbers": b64encode(board.read_bytes())}))
    assert (q["settings"]["width_mm"], q["settings"]["height_mm"], q["settings"]["layers"]) == (80, 50, 4)
    assert q["sources"]["layers"] == "job file" and q["settings"]["via_in_pad"] == 3
    assert any(s["key"] == "backdrill" for s in q["switches"])
    assert "</script><tag>" not in standalone(q)


def test_agent_missing_price_and_comparison(ws):
    from jlcq.reports import analyze
    example = analyze(ws, {"example": True})
    finish = next(r for r in example["switches"] if r["key"] == "finish")
    assert finish["delta"] == 12.40
    assert finish["options"][0]["total"] == 82.23
    board = Path(__file__).parent / "data/plain2-gerbers.zip"
    files = {"gerbers": b64encode(board.read_bytes()), "bom": b64encode(b"part,qty\nunknown,1\n")}
    q = analyze(ws, dict(files=files))
    assert q["status"] == "partial" and q["missing_prices"] == ["unknown"]
    assert any(s["key"] == "finish" for s in q["switches"])
    assert q["breaks"][5] == q["total"]


def test_upload_infers_counts_and_reprices_after_cleanup(ws):
    from jlcq.reports import analyze, reprice, snapshot
    from jlcq.web import STATIC

    board = Path(__file__).parent / "data/plain2-gerbers.zip"
    files = {"gerbers": b64encode(board.read_bytes()),
             "bom": b64encode(b'part,designator,type,joints,unit_price,extra\nchip,"U1,U2",basic,8,1.5,0\n')}
    q = analyze(ws, dict(files=files))
    assert 'type="number"' not in (STATIC / "index.html").read_text().split("<dialog")[1]
    assert q["count"] == 5 and q["parts"][0]["buy"] == 10
    assert q["parts"][0]["refs"] == ["U1", "U2"]
    assert q["artwork"]["loops"]
    for path in ws.root.iterdir():
        if path.is_file():
            path.unlink()
    ws.db = None
    changed = reprice(ws, {"qty": 25, "finish": "enig"})
    assert changed["parts"][0]["cost"] == 75
    assert any(l["key"] == "setup" for l in changed["pcba"]["lines"])
    assert reprice(ws, {})["total"] == q["total"]
    assert '"simulations": [' in snapshot(ws, q)


def test_demo_parts_reconcile(ws):
    from jlcq.reports import analyze
    q = analyze(ws, {"example": True})
    assert len(q["parts"]) == 12
    assert sum(p["cost"] for p in q["parts"]) == pytest.approx(36.50)
    assert q["artwork"]["pads"] and q["artwork"]["tracks"]
