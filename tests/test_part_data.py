"""The parts cache, and parts that JLC's assembly library doesn't list."""
import io
import json
import time
from base64 import b64encode
from pathlib import Path

import pytest

from jlcq import cli, parts
from jlcq.parts import PartDB

BOARD = str(Path(__file__).parent / "data/plain2-gerbers.zip")
DAY = 86400


def test_part_not_in_assembly_library(analyze, db):
    part = dict(type="extended", package="0402", jlc_detail=True, jlc_price=1, jlc_stock=3000)
    st = analyze("part,qty\nC7,1\n", db=db({"C7": dict(part, errors=["JLC library: not found (...)"])}, offline=True))
    assert not st.incomplete and st.lines[0].in_library is False
    assert analyze("part,qty\nC7,1\n", db=db({}, offline=True)).lines[0].in_library is None       # nobody has looked
    assert [w for w in st.warnings if "C7: not in JLC's assembly library" in w and "Check it on the order form" in w]
    st = analyze("part,qty\nC7,1\n", db=db({"C7": dict(part, errors=["JLC library: timed out"])}, offline=True))
    assert not st.incomplete and st.lines[0].in_library


def test_part_outside_jlc_library(run, tmp_path, monkeypatch):
    db = PartDB(tmp_path / "parts.json", offline=True)
    known = dict(type="extended", package="0603", jlc_price=1)
    db.data = {"C1": dict(known, lcsc="C1", errors=["JLC library: not found (not assemblable from JLC stock?)"]),
               "C2": dict(known, lcsc="C2", errors=["JLC library: timed out"])}
    monkeypatch.setattr(cli, "_db", lambda a: db)
    bom = tmp_path / "bom.csv"
    bom.write_text("part,qty\nC1,1\nC2,1\n")
    total, note = run("quote", BOARD, "--bom", bom, "-q", 5).splitlines()[-2:]
    assert "ORDER TOTAL" in total and "library according to jlcsearch: C1. JLC may refuse" in note
    table = run("quote", BOARD, "--bom", bom, "-q", "5,10").splitlines()
    assert "incomplete" not in table[1]


def test_report_names_parts_outside_jlc_library(ws):
    from jlcq.reports import analyze
    ws.db.data = {"C1": dict(lcsc="C1", jlc_price=1, errors=["JLC library: not found (not assemblable from JLC stock?)"]),
                  "C2": dict(lcsc="C2", jlc_price=1, errors=["JLC library: timed out"])}
    board = Path(__file__).parent / "data/plain2-gerbers.zip"
    q = analyze(ws, dict(files={"gerbers": b64encode(board.read_bytes()), "bom": b64encode(b"part,qty\nC1,1\nC2,1\n")}))
    assert q["not_in_library"] == ["C1"]


@pytest.mark.parametrize("price, status, code", [("0.01", "estimated", 0), ("", "partial", cli.NO_PRICE)])
def test_report_ends_with_the_exit_code_of_a_quote(run, tmp_path, price, status, code):
    bom = tmp_path / "bom.csv"
    bom.write_text(f"part,qty,type,unit_price\nX,1,basic,{price}\n")
    out = json.loads(run("report", BOARD, "--bom", bom, "-o", tmp_path / "board.html", code=code))
    assert out["status"] == status and (tmp_path / "board.html").exists()
    assert any("only with a CPL" in w for w in out["warnings"])


def test_missing_price_says_why(analyze, db):
    st = analyze("part,qty,type\nC8,1,basic\nC9,1,basic\nX,1,basic\n", db=db({"C9": dict(package="0402")}, offline=True))
    c8, c9, x = [next(w for w in st.warnings if w.startswith(part + ": no")) for part in ("C8", "C9", "X")]
    assert "no cached part data" in c8 and "'jlcq parts C8'" in c8 and "unit_price" in c8
    assert "no price found (add unit_price)" in c9 and "LCSC number" in x


ANSWERS = {      # C1 is a preferred, Standard-only part. The library lists no other part.
    "wmsc.lcsc.com": {"result": {"encapStandard": "0402", "productPriceList": [{"ladder": 1, "usdPrice": 2}]}},
    "jlcsearch.tscircuit.com": {"components": [{"lcsc": 1, "is_preferred": True, "price": 1.5}]},
    "cart.jlcpcb.com": {"data": {"prices": [{"startNumber": 1, "productPrice": 1}], "lossNumber": 4, "leastNumber": 5,
                                 "componentProductType": 2, "componentLibraryType": "expand"}},
}


@pytest.fixture
def network(monkeypatch):
    """Fake part sources. Returns (down, asked): hosts that time out, and the host of every request."""
    down, asked = set(), []

    def urlopen(req, timeout):
        asked.append(req.host)
        if req.host in down:
            raise TimeoutError("timed out")
        return io.BytesIO(json.dumps(ANSWERS[req.host]).encode())

    monkeypatch.setattr(parts.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(parts, "PAUSE_S", 0)
    return down, asked


def test_failed_source_is_asked_again(tmp_path, network):
    down, asked = network
    down.add("jlcsearch.tscircuit.com")
    for kind in ("extended", "preferred", "preferred"):
        db = PartDB(tmp_path / "parts.json")
        assert db.get("C1").type == kind and db.get("C1").in_library
        db.save()
        down.clear()
    assert len(asked) == 6
    assert not PartDB(tmp_path / "parts.json").get("C2").in_library


def test_source_that_never_answered(tmp_path, network):
    """There is no older data to fall back on, so nothing may claim that, and the answers of today keep today's date."""
    down, _ = network
    f = tmp_path / "parts.json"
    down.add("jlcsearch.tscircuit.com")
    old = PartDB(f)
    old.get("C1")
    old.data["C1"]["fetched_at"] -= 100 * DAY
    old.save()
    info = PartDB(f).get("C1")
    assert info.errors == ["JLC library: timed out"] and info.type == "extended"
    assert time.time() - info.fetched_at < DAY


def test_refresh_keeps_what_did_not_answer(tmp_path, network, analyze):
    down, asked = network
    f = tmp_path / "parts.json"
    old = PartDB(f)
    old.get("C1")
    old.data["C1"]["fetched_at"] = then = time.time() - 100 * DAY
    old.save()
    del asked[:]
    down.add("cart.jlcpcb.com")
    info = PartDB(f, refresh=True).get("C1")
    assert (info.jlc_loss, info.std_only, info.jlc_ladder, info.type) == (4, True, [[1, 1.0]], "preferred")
    down.update(ANSWERS)
    db = PartDB(f, refresh=True)
    date = time.strftime("%Y-%m-%d", time.localtime(then))
    for boards in (5, 10, 30):
        st = analyze("part,qty\nC1,1\n", boards, db)
        assert st.lines[0].unit == 1
        assert any("could not refresh (LCSC: timed out" in w and f"using data of {date}" in w for w in st.warnings)
    db.save()
    assert len(asked) == 6 and json.loads(f.read_text())["C1"]["errors"] == []


def test_cached_fields_fill_gaps_only(tmp_path, network, monkeypatch):
    down, _ = network
    f = tmp_path / "parts.json"
    then = time.time() - 20 * DAY
    old = dict(lcsc="C1", package="Plugin,P=5mm", tht=True, jlc_price=0.5, fetched_at=then)

    def refreshed(*failing, **cached):
        f.write_text(json.dumps({"C1": {**old, **cached}}))
        down.clear()
        down.update(failing)
        return PartDB(f).get("C1")
    info = refreshed("cart.jlcpcb.com", errors=["JLC detail: timed out"])
    assert info.jlc_price == 1.5 and time.time() - info.fetched_at < DAY           # today's price from the library
    assert refreshed("jlcsearch.tscircuit.com", type="preferred").type == "preferred"      # JLC detail says "extended"
    monkeypatch.setitem(ANSWERS, "wmsc.lcsc.com", {"result": None})
    monkeypatch.setitem(ANSWERS, "cart.jlcpcb.com", {"data": None})
    info = refreshed("jlcsearch.tscircuit.com")                                    # the only source of this part
    assert (info.package, info.tht, info.jlc_price) == ("Plugin,P=5mm", True, 0.5)
    assert info.fetched_at == then
    library = {"components": [{"lcsc": 1, "price": 1.5, "package": "Plugin,P=5mm"}]}
    monkeypatch.setitem(ANSWERS, "jlcsearch.tscircuit.com", library)
    assert refreshed("wmsc.lcsc.com", tht=False).tht                               # the library's answer counts


def test_old_offline_data_is_named(analyze, db):
    data = {c: dict(type="basic", package="0402", jlc_price=1, fetched_at=time.time() - age * DAY)
            for c, age in (("C1", 100), ("C2", 1), ("C3", 20))}
    old, = analyze("part,qty\nC1,1\nC2,1\nC3,1\n", db=db(data, offline=True)).warnings
    assert "older than 14 days" in old and "'jlcq parts C1 C3'" in old


def test_where_an_installed_package_keeps_its_cache(monkeypatch, tmp_path):
    monkeypatch.setattr(parts, "__file__", str(tmp_path / "lib/jlcq/parts.py"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    assert PartDB().path == tmp_path / "cache/jlcq/parts.json"
    monkeypatch.delenv("XDG_CACHE_HOME")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    assert PartDB().path == tmp_path / ".cache/jlcq/parts.json"

    def nobody():
        raise RuntimeError("Could not determine home directory.")
    monkeypatch.setattr(Path, "home", nobody)
    with pytest.raises(ValueError, match="set XDG_CACHE_HOME"):
        PartDB()


def test_cache_file_survives(tmp_path, network, capsys):
    f = tmp_path / "parts.json"
    one, two = PartDB(f), PartDB(f)
    one.get("C1"), two.get("C2")
    one.save(), two.save()
    assert set(json.loads(f.read_text())) == {"C1", "C2"}
    f.write_text(f.read_text()[:200])
    assert PartDB(f, offline=True).get("C1") is None
    assert "parts.json.bad" in capsys.readouterr().err and (tmp_path / "parts.json.bad").exists()
    assert not PartDB(f, offline=True).data and not capsys.readouterr().err
    assert sorted(x.name for x in tmp_path.iterdir()) == ["parts.json.bad"]


def test_a_cache_that_cannot_be_written(tmp_path, network, capsys):
    (tmp_path / "file").touch()
    db = PartDB(tmp_path / "file/parts.json")
    assert db.get("C1").jlc_price == 1
    db.save()                       # the quote is already on stdout, and good
    assert "couldn't be kept" in capsys.readouterr().err
