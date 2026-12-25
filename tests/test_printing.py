"""3D printed parts: what JLC3DP takes, what it refuses, and orders that hold them. Prices are checked against the form's
in test_observations.py."""
import json
from pathlib import Path

import pytest

from jlcq import cli
from jlcq.jobs import quote_order
from jlcq.printing import PrintSpec, compare, delivery, quote_print
from make_test_parts import blocks, box, write_stl

PART = dict(size="40x30x20", volume_cm3=19.98, area_cm2=59.0)


@pytest.fixture
def quote(p):
    return lambda **k: quote_print(PrintSpec.from_dict({**PART, **k}), p)


def test_catalogue_is_complete(p):
    rules = p["printing"]
    assert len(rules["materials"]) >= 38 and not any("expedited" in rules["materials"][m]["lead"] for m in rules["not_expedited"])
    for key, m in rules["materials"].items():
        assert m["technology"] in rules["technologies"] and "standard" in m["lead"] and m["colors"], key
        for color in m["colors"].values():
            assert set(color["finishes"]) <= set(rules["finishes"]) and {color["preselected"], *color["required"]} <= {None, *color["finishes"]}
    for f in rules["finishes"].values():
        assert set(f.get("only", [])) <= set(rules["materials"])


def test_names_are_found_by_their_words(quote, p):
    assert quote(material="9600").title == quote(material="9600 Resin").title == "3D print 9600 Resin White, sanding x1"
    q = quote(material="pa12 hp", finish="none")
    assert (q.title, q.material, q.color, q.finish) == ("3D print PA12-HP Nylon Black x1", "pa12-hp-nylon", "Black", [])
    assert quote(material="PA12-HP Nylon", color="natural").items() == quote(material="pa12-hp-nylon", color="Natural Gray").items()
    assert quote(material=8228).material == "8228-resin" and quote(finish=False).finish == quote(finish="none").finish == quote(finish=[]).finish == []
    for wrong in dict(material="nylon"), dict(material="unobtainium"), dict(material="pla-p", color="purple"):
        with pytest.raises(ValueError, match="Choose one of: "):
            quote(**wrong)


@pytest.mark.parametrize("spec, why", [
    (dict(size="9x2x1"), "Too small for 9600 Resin"),
    (dict(size="800x10x10"), "Too large for 9600 Resin"),
    (dict(size="0.04x0.03x0.02"), "drawn in inches or metres"),
    (dict(finish="polishing"), "offers no polishing for 9600 Resin White, only: "),
    (dict(finish="spray-painting"), "Choose how: spray-painting/glossy"),
    (dict(finish="spray-painting/matte/pink"), "Choose how"),
    (dict(finish="sanding/fine"), "comes in one kind only"),
    (dict(finish=["sanding", "sanding"]), "there twice"),
    (dict(finish="sanding", size="12x8x8", volume_cm3=0.7), "sands no part"),
    (dict(material="8001 Resin", color="Transparent", finish="none"), "doesn't let you leave out oil spraying"),
    (dict(material="8001 Resin", color="Transparent", area_cm2=0), "charged by surface: set area_cm2"),
    (dict(material="aluminum-6061", inserts=2), "no threaded inserts"),
    (dict(inserts=2, insert_size="M2"), "no insert 'M2', only"),
    (dict(material="x-resin", qty=6), "at most 5 pieces"),
    (dict(material="pa12s", build="expedited"), "no expedited build"),
    (dict(build="expedited", size="230x30x20"), "expedited only up to 220x220x220 mm"),
    (dict(material="black-resin", build="expedited", qty=100), "no expedited build for 50 pieces or more"),
    (dict(material="bj-316l", size=""), "little of its box: set size"),
])
def test_what_the_form_refuses_gets_no_price(quote, spec, why):
    q = quote(**spec)
    assert q.price is None and not q.lines and any(why in text for text in q.refused.values()), q.refused


@pytest.mark.parametrize("wrong", [
    dict(volume_cm3=0), dict(volume_cm3=float("inf")), dict(volume_cm3="big"), dict(size="40x30"), dict(size="axbxc"),
    dict(size="nanx1x1"), dict(size=[40, -30, 20]), dict(size=40), dict(area_cm2=-9), dict(area_cm2=float("inf")),
    dict(qty=0), dict(qty=1.5), dict(inserts=-1), dict(insert_size="M3*4*5"), dict(build="slow"),
    dict(infill=20), dict(finish=3), dict(finish=True), dict(finish=["sanding", 3]),
])
def test_unusable_numbers(quote, wrong):
    with pytest.raises(ValueError):
        quote(**wrong)


def test_notes_say_what_the_price_leaves_out(quote):
    notes = lambda **k: " ".join(quote(**k).warnings)
    assert not notes()
    assert "from $8 a piece" in notes(size="250x30x20") and not notes(size="249x30x20")
    assert "40% off" in notes(material="imagine-black")
    assert "drawing" in notes(inserts=4)
    assert "size limits" in notes(size="0x0x0")
    assert "Not sanded" in notes(size="12x8x8", volume_cm3=0.7)


def test_one_piece_with_inserts_costs_a_double_minimum(quote):
    fee = lambda **k: round(quote(finish="none", **k).items()["finishing"], 2)
    assert fee(inserts=1) == fee(inserts=3) == fee(inserts=4) == 2.11
    assert fee(inserts=1, qty=2) == 2.10 and fee(inserts=1, other_inserts=True) == 1.05


def test_same_part_in_every_material(p):
    rows = compare(PrintSpec.from_dict(PART), p)
    prices = [r["standard"]["total"] for r in rows if r["standard"]["total"]]
    assert len(rows) == len(p["printing"]["materials"]) and prices == sorted(prices) and len(prices) > 30
    small = compare(PrintSpec.from_dict({**PART, "size": "20x20x10"}), p)
    assert "Too small" in next(r for r in small if r["material"] == "abs")["standard"]["why"]
    resin = next(r for r in compare(PrintSpec.from_dict({**PART, "finish": "none", "inserts": 4}), p) if r["material"] == "9600-resin")
    assert (resin["color"], resin["finish"]) == ("White", ["sanding"]) and resin in rows


def test_finishes_and_inserts_are_told_apart(quote):
    q = quote(finish="sanding,spray-painting/matte/black", inserts=4)
    line = next(l for l in q.lines if l.key == "finishing")
    assert q.finish == ["sanding", "spray-painting/matte/black"]
    assert line.note == "1 x 3.76, spray painting matte black 1.65, 4 threaded inserts 2.11"      # sanding is free
    painted = quote(material="pa12-hp", finish="painted")
    assert len(painted.refused) == 1 and "offers no painted" in painted.warnings[-1]
    assert "In Natural Gray it does" in " ".join(quote(material="pa12-hp", color="Black", finish="spray-painting/matte/red").warnings)


def test_delivery(quote, p):
    d = delivery([quote(qty=10)], "th", p)
    assert d["kg"] == 0.49 and d["services"][0] == dict(service="Economical Global Direct Line", cost=6.6, days="7-9 business days")
    over_40_dollars = delivery([quote(qty=10, finish="spray-painting/matte/red", material="8228")], "TH", p)
    assert "Economical" not in str(over_40_dollars) and over_40_dollars["services"]
    heavy = delivery([quote(qty=500)], "US", p)
    assert not heavy["services"] and "up to 5 kg" in heavy["note"]
    unknown = delivery([quote(), quote(size="")], "US", p)
    assert unknown["kg"] is None and not unknown["services"] and "every part its size" in unknown["note"]
    for wrong in "XX", 5:
        with pytest.raises(ValueError, match="only for US, CA"):
            delivery([quote()], wrong, p)


BOARD = {"size": "50x50", "qty": 5}


def test_order_of_boards_and_prints(p, tmp_path):
    order = {"pcb": BOARD, "print": [{**PART, "per_board": 2}, {**PART, "material": "pla-p", "qty": 3}]}
    board, two_each, three = quote_order(order, tmp_path, p, 10)
    assert (board.qty, two_each.qty, three.qty) == (10, 20, 3)
    assert board.quote.total == quote_order({"pcb": BOARD}, tmp_path, p, 10)[0].quote.total
    assert [i.qty for i in quote_order({"print": [PART]}, tmp_path, p, 7)] == [7]
    panel = {**BOARD, "panel": "jlc", "panel_x": 2, "panel_y": 2}          # without assembly the quantity counts panels
    each = {"print": [{**PART, "per_board": 1}]}
    assert [i.qty for i in quote_order({"pcb": panel, **each}, tmp_path, p, 5)] == [20, 20]
    assert [i.qty for i in quote_order({"pcb": panel, "pcba": {"smt_joints": 9}, **each}, tmp_path, p, 6)] == [20, 6, 6]
    inserts = quote_order({"print": [{**PART, "inserts": 1}, {**PART, "inserts": 1}]}, tmp_path, p, None)
    assert [i.quote.items()["finishing"] for i in inserts] == [1.05, 1.05]
    own_panel = {**BOARD, "panel": "customer"}            # nobody knows how many boards are on it
    for wrong in ({"print": [{**PART, "per_board": 1}]}, {"pcb": BOARD, "print": [{**PART, "per_board": 1, "qty": 2}]}, {"print": PART},
                  {"print": ["lid.stl"]}, {"print": [{"file": ["a.stl", "b.stl"]}]}, {"pcb": own_panel, **each}):
        with pytest.raises(ValueError):
            quote_order(wrong, tmp_path, p, None)


NUMBERS = ["-s", "size=40x30x20", "-s", "volume_cm3=19.98", "-s", "area_cm2=59"]


def test_print_command(run):
    out = run("print", *NUMBERS, "--to", "US")
    assert "TOTAL                                    1.56" in out and "Global Standard Direct Line" in out
    assert "Each piece 19.98 cm3, 59 cm2 of surface, 40x30x20 mm" in out
    out = run("print", "-s", "volume_cm3=100", "--to", "US")
    assert "to US (prices of" in out and "every part its size" in out and "Direct Line" not in out
    out = run("print", *NUMBERS, "-q", "1,10,100")
    assert [line.split() for line in out.splitlines()][1:3] == [["1", "1.56", "1.5600"], ["10", "15.60", "1.5600"]]
    out = run("print", *NUMBERS, "-s", "material=x-resin", "-q", "1,10", code=cli.NO_PRICE)
    assert "incomplete" in out and "at most 5 pieces" in out
    out = run("print", *NUMBERS, "--to", "TH", "-q", "1,10,1000")
    assert "to TH, not in the total, for 10: 6.60, Economical Global Direct Line" in out and "for 1000: Delivery prices were read up to" in out
    for zero in "0", "0,10":
        run("print", *NUMBERS, "-q", zero, code="error: quantity must be positive" if zero == "0" else cli.NO_PRICE)
    out = run("materials")
    assert "9600-resin" in out and "spray-painting/glossy/red" in out and "sanding (preselected)" in out


def test_every_material_next_to_the_price(run):
    out = run("print", *NUMBERS, "--compare", "-q", 10)
    assert "TOTAL                                   15.60" in out and out.count("\n") > 38 and "Too small" not in out
    assert next(line for line in out.splitlines() if "  9600-resin " in line).split()[2] == "15.60"
    order = json.loads(run("print", *NUMBERS, "--compare", "--json"))["orders"][0]
    assert len(order["items"][0]["materials"]) >= 38
    run("print", *NUMBERS, "--compare", "-q", "1,2", code="error: --compare takes one quantity")


def test_json_output(run, tmp_path):
    data = json.loads(run("print", *NUMBERS, "--json", "--to", "US", "-q", "1,2"))
    assert data["currency"] == "USD" and [o["total"] for o in data["orders"]] == [1.56, 3.12]
    order = data["orders"][0]
    assert order["complete"] and order["items"][0]["build_hours"] == 72 and order["print_delivery"]["country"] == "US"
    order = json.loads(run("print", *NUMBERS, "--json", "-s", "size=900x9x9", code=cli.NO_PRICE))["orders"][0]
    assert order["total"] is None and order["items"][0]["total"] is None and "Too large" in order["items"][0]["refused"][0]
    job = tmp_path / "order.toml"
    job.write_text('[pcb]\nsize = "50x50"\nqty = 5\n[pcba]\nsmt_joints = 10\n[[print]]\nsize = "40x30x20"\nvolume_cm3 = 19.98\n')
    order = json.loads(run("quote", job, "--json", "--offline"))["orders"][0]
    assert [i["kind"] for i in order["items"]] == ["pcb", "assembly", "print"]
    assert order["total"] == round(sum(i["total"] for i in order["items"]), 2)
    assert json.loads(run("materials", "--json"))["materials"]["9600-resin"]["colors"]["White"]["preselected"] == "sanding"


@pytest.mark.parametrize("options, why", [
    (["layers=1", "backdrill=true"], "doesn't offer backdrill"), (["finish=eniig"], "unknown finish 'eniig' (known: enig, "),
    (["qty=7"], "fixed quantities: not 7, but 10"), (["base_material=flex"], "on another form"),
])
def test_a_board_that_cannot_be_ordered_has_no_total(run, options, why):
    board = ["pcb", *(word for option in options for word in ("-s", option))]
    order = json.loads(run(*board, "--json", code=cli.NO_PRICE))["orders"][0]
    assert order["total"] is None and not order["complete"] and why in order["items"][0]["refused"][0]
    assert "PARTIAL TOTAL" in run(*board, code=cli.NO_PRICE)
    assert "incomplete:" in run(*board, "-q", "7,8", code=cli.NO_PRICE)


def test_order_as_a_web_page(run, tmp_path):
    job, page = tmp_path / "order.toml", tmp_path / "order.html"
    job.write_text('[pcb]\nsize = "50x50"\nqty = 5\n[[print]]\nname = "</script><b>"\nsize = "40x30x20"\nvolume_cm3 = 19.98\n')
    out = run("quote", job, "--html", page)
    html = page.read_text()
    assert "ORDER TOTAL" in out and "</script><b>" not in html and 'src="' not in html
    saved = json.loads(html.split("window.savedOrder=")[1].split(";\n")[0])
    assert [i["kind"] for i in saved["items"]] == ["pcb", "print"] and len(saved["items"][1]["materials"]) >= 38
    run("quote", job, "--html", page, "-q", "5,10", code="error: --html takes one quantity")
    order = job.read_text()
    run("quote", job, "--html", job, code=2)             # like `jlcq print --html *.stl`, it would overwrite the user's file
    assert job.read_text() == order


def test_a_page_to_pass_on_names_no_folders(run, tmp_path):
    board, lid, page = Path(__file__).parent / "data/plain2-gerbers.zip", tmp_path / "lid.stl", tmp_path / "order.html"
    write_stl(blocks([box(20, 20, 20)]), lid)
    for command, file in ("quote", board), ("print", lid):
        shown = run(command, file, "--html", page) + page.read_text()
        assert file.name in shown and str(file.parent) not in shown


def test_model_files_in_an_order(run, tmp_path):
    lid = tmp_path / "lid.stl"
    write_stl(blocks([box(199.99999, 30, 2)]), lid)
    item = json.loads(run("print", lid, "-s", "material=pa12-hp", "--json"))["orders"][0]["items"][0]
    assert "lid.stl" in item["title"] and item["spec"]["size"] == [200, 30, 2]       # the form rounds like this
    figures = ["-s", "volume_cm3=12", "-s", "area_cm2=129.2", "-s", "size=200x30x2"]
    assert item["total"] == json.loads(run("print", *figures, "-s", "material=pa12-hp", "--json"))["orders"][0]["total"]
    job = tmp_path / "order.toml"
    job.write_text('[[print]]\nfile = "lid.stl"\nqty = 2\n[[print]]\nname = "Lid"\nfile = "lid.stl"\nmaterial = "pla-p"\nsize = "150x30x12"\n')
    first, second = json.loads(run("quote", job, "--json"))["orders"][0]["items"]
    assert "lid.stl" in first["title"] and second["title"].endswith(": Lid")
    assert first["spec"]["volume_cm3"] == second["spec"]["volume_cm3"] and second["spec"]["size"] == [150, 30, 12]


def test_separate_bodies_get_no_price(run, tmp_path):
    two = tmp_path / "two.stl"
    write_stl(blocks([box(20, 20, 20), box(20, 20, 20, (30, 0, 0))]), two)
    out = run("print", two, code=cli.NO_PRICE)
    assert "NO PRICE" in out and "holds 2 separate bodies" in out
