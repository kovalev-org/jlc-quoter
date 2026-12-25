"""Run the same Python dispatch used by Pyodide without a network connection."""
import base64
import json
from pathlib import Path
import runpy

import pytest

from jlcq.web import STATIC
from make_test_parts import blocks, box, write_stl


@pytest.fixture
def browser(tmp_path, monkeypatch, p):
    monkeypatch.chdir(tmp_path)
    Path("rates.json").write_text(json.dumps(p))
    call = runpy.run_path(str(STATIC / "browser_engine.py"))["call"]
    return lambda method, **data: json.loads(call(method, json.dumps(data)))


def files():
    board = Path(__file__).parent / "data/plain2-gerbers.zip"
    bom = b'LCSC Part #,Designator,unit_price,DNP\nc123,"R1,R2",0.5,\nC234,U1,,\nC999,D1,,yes\n'
    return dict(gerbers=base64.b64encode(board.read_bytes()).decode(),
                bom=base64.b64encode(bom).decode())


def test_shortage_reprices_assembly_and_respects_overrides(browser):
    assert browser("codes", bom=files()["bom"]) == ["C123", "C234"]
    catalog = dict(C123=dict(lcsc="C123", type="basic", jlc_price=25, jlc_stock=500,
                             jlc_detail=True, jlc_loss=2, jlc_least=12),
                   C234=dict(lcsc="C234", type="extended", std_only=True, xray=True,
                             jlc_ladder=[[1, 4], [10, 3]], jlc_stock=4, jlc_detail=True))
    q = browser("report", files=files(), catalog=catalog, lookupParts=True)
    assert q["assembly_tier"] == "standard" and q["parts"][0]["unit"] == .5
    assert q["out_of_stock"] == ["C234"] and not q["unknown_stock"]
    alt = q["available_assembly"]
    assert alt["assembly_tier"] == "economic" and alt["total"] < q["total"]
    assert alt["hand_solder"][0]["refs"] == ["U1"] and alt["hand_solder"][0]["quantity"] == 5
    assert any(l["key"] == "xray" for l in q["pcba"]["lines"])
    assert not any(l["key"] == "xray" for l in alt["pcba"]["lines"])
    more = browser("reprice", changes={"qty": 10})
    assert more["parts"][1]["unit"] == 3
    assert more["available_assembly"]["hand_solder"][0]["quantity"] == 10
    assert browser("reprice", changes={})["total"] == q["total"]


def test_no_stock_and_no_prices_are_distinct(browser):
    q = browser("report", files=files())
    assert q["missing_prices"] == ["C234"] and q["unknown_stock"] == ["C123", "C234"]
    assert not q["out_of_stock"]
    catalog = {c: dict(lcsc=c, jlc_stock=0, jlc_price=.5) for c in q["unknown_stock"]}
    alt = browser("report", files=files(), catalog=catalog)["available_assembly"]
    assert alt["pcba"] is None and len(alt["hand_solder"]) == 2
    q = browser("report", files=files(), assembly="standard", includeAlternatives=False)
    assert "available_assembly" not in q and q["assembly_tier"] == "standard"


def test_a_board_jlc_does_not_sell_says_so(browser):
    q = browser("report", files={"gerbers": files()["gerbers"]}, qty=7)
    assert q["status"] == "refused" and q["full_assembly"]["total"] is None and "not 7, but 10" in str(q["refused"])
    assert q["bare_pcb"]["total"] is None and q["available_assembly"]["total"] is None
    ten = browser("reprice", changes={"qty": 10})
    assert ten["status"] == "estimated" and ten["bare_pcb"]["total"] == ten["total"]
    q = browser("report", files=files(), qty=7)             # with assembly the order buys ten
    assert not q["refused"] and (q["bare_pcb"]["quantity"], q["bare_pcb"]["total"]) == (10, ten["total"])


def test_reprice_needs_a_quote_and_a_known_quantity(browser):
    with pytest.raises(ValueError, match="quote first"):
        browser("reprice", changes={"qty": 10})
    browser("report", files={"gerbers": files()["gerbers"]}, qty=30)
    with pytest.raises(ValueError, match="from: 5, 10, 25, 30, 50, 100"):
        browser("reprice", changes={"qty": 7})


def test_automatic_unpriced_fallback_and_bare_board(browser):
    q = browser("report", files=files(), catalog={"C234": {"std_only": True}})
    assert q["full_assembly"]["total"] is None
    assert q["full_assembly"]["subtotal"] == q["total"]
    assert q["assembly_tier"] == "standard"
    alt = q["available_assembly"]
    assert not alt["incomplete"] and alt["assembly_tier"] == "economic"
    assert alt["hand_solder"][0]["reasons"] == ["unpriced"]
    assert alt["unknown_stock"] == ["C123"]


def test_unpriced_unnamed_lines_and_all_omitted(browser):
    data = files()
    data["bom"] = base64.b64encode(b"comment,designator,unit_price\nchip,U1,\nchip,U2,1.25\n,U3,\n").decode()
    q = browser("report", files=data)
    alt = q["available_assembly"]
    assert [p["refs"] for p in alt["parts"]] == [["U2"]]
    assert [p["refs"] for p in alt["hand_solder"]] == [["U1"], ["U3"]]
    data["bom"] = base64.b64encode(b"part,qty\nC111,2\n").decode()
    q = browser("report", files=data, catalog={"C111":{"jlc_stock":0}})
    assert q["available_assembly"]["total"] == q["bare_pcb"]["total"]
    assert q["available_assembly"]["pcba"] is None
    assert q["available_assembly"]["hand_solder"][0]["reasons"] == ["unpriced", "insufficient_stock"]


def test_printed_parts(browser, tmp_path):
    model = b"v 0 0 0\nv 30 0 0\nv 0 30 0\nv 0 0 30\nf 1 3 2\nf 1 2 4\nf 1 4 3\nf 2 3 4\n"
    measure = runpy.run_path(str(STATIC / "browser_engine.py"))["call_measure"]
    part = json.loads(measure("corner.obj", model))
    assert (part["volume_cm3"], part["size"], part["problems"]) == (4.5, "30x30x30", [])
    order = browser("print", parts=[{**part, "qty": 2, "problems": ["The mesh isn't closed"]},dict(volume_cm3=5, size="20x20x20", material="x-resin", qty=9)], to="US")
    cube, refused = order["items"]
    assert cube["title"].endswith("x2: corner.obj") and cube["material"] == "9600-resin" and cube["finish"] == ["sanding"]
    assert len(cube["materials"]) == len(browser("materials")["materials"]) and cube["warnings"] == ["The mesh isn't closed"]
    assert order["total"] is None and refused["refused"] and "print_delivery" not in order
    write_stl(blocks([box(20, 20, 20)]), tmp_path / "a.stl")          # what the page's CAD library makes of a STEP file
    solid = json.loads(measure("block.step", (tmp_path / "a.stl").read_bytes(), [12]))
    assert solid["bodies"] == 1 and browser("print", parts=[solid])["complete"]
    with pytest.raises(ValueError, match="measure the model file first"):
        browser("print", parts=[{"file": "corner.obj"}])


def test_shared_report_freezes_selected_design_and_reprices(browser):
    import gzip
    data = files()
    original = browser("report", files=data, name="Left", catalog={
        "C234": {"jlc_price": 2, "jlc_stock": 6, "mfr": "catalog-only-value"}})
    changes = {"qty": 10, "finish": "enig"}
    selected = browser("reprice", changes=changes)
    handoff = browser("snapshot", changes=changes)
    raw = gzip.decompress(base64.urlsafe_b64decode(handoff["packed"] + "===")).decode()
    saved = json.loads(raw)
    assert saved["total"] == selected["total"] == handoff["total"]
    assert saved["changes"] == {} and saved["artwork"] == original["artwork"]
    assert not any(value in raw for value in [*data.values(), "catalog-only-value"])
    assert saved["available_assembly"]["hand_solder"][0]["quantity"] == 10
    five = next(s["result"] for s in saved["simulations"] if s["key"] == "qty" and s["value"] == 5)
    assert five["settings"]["finish"] == "enig"
    assert five["total"] == browser("reprice", changes={"finish": "enig"})["total"]
    assert not five["available_assembly"]["hand_solder"]
    assert browser("reprice", changes={})["total"] == original["total"]
