"""Offline quotes using the production files, without any design file."""
import zipfile

import pytest

from jlcq import bom, cli
from jlcq.jobs import _job_quotes
from jlcq.gerber import Gerber, excellon
from jlcq.parts import PartDB
from jlcq.placements import infer_pads, read_cpl


@pytest.fixture
def production(tmp_path):
    board = tmp_path / "board.zip"
    with zipfile.ZipFile(board, "w") as z:
        outline = Gerber("Profile,NP")
        outline.line("C,0.1", [(0, 0), (40, 0), (40, 30), (0, 30), (0, 0)])
        z.writestr("board.GKO", outline.text())
        for ext, role in (("GBL", "Copper,L2,Bot"), ("GTL", "Copper,L1,Top"),
                          ("GTS", "Soldermask,Top"), ("GTP", "Paste,Top")):
            g = Gerber(role)
            if ext != "GBL":
                for x in (8, 12):
                    for y in (9, 10, 11):
                        g.flash("R,0.5X0.5", x, y)
                if ext == "GTP":
                    for x in (9.7, 10.3):
                        g.flash("R,0.4X0.4", x, 10)
                else:
                    g.flash("R,1.5X1.5", 10, 10)
                    g.flash("C,1.6", 25, 20)
            z.writestr("board." + ext, g.text())
        z.writestr("board.drl", excellon([(25, 20, .8)], True))
    b, c = tmp_path / "bom.csv", tmp_path / "cpl.csv"
    b.write_text("part,Designator,type,unit_price,mount\nchip,U1,basic,1,smt\nloop,TP1,extended,.1,tht\n")
    c.write_text("Designator,Mid X,Mid Y,Layer,Rotation\nU1,10mm,10mm,Top,90\nTP1,25,20,Top,0\n")
    return board, b, c


def test_plain_layers_and_direct_quote(production, run):
    board, b, c = production
    assert infer_pads(board, read_cpl(c)) == {"U1": 7, "TP1": 1}
    out = run("quote", board, "--bom", b, "--cpl", c, "--offline", "-q", 5)
    assert "7 SMT + 1 THT" in out and "geometry" in out
    assert "ORDER TOTAL" in out and "40x30" in out and "Assembly (economic)" in out


def test_ambiguous_or_offset_placements(production):
    board, _, c = production
    with c.open("a") as f:
        f.write("U2,10.2,10,Top,0\nU3,30,25,Bottom,0\n")
    assert infer_pads(board, read_cpl(c)) == {"TP1": 1}


def test_unpriced_component(production, run):
    board, b, c = production
    b.write_text("part,Designator\nunknown,U1\n")
    for more, text in ([], "PARTIAL TOTAL"), (["-q", "5,10"], "incomplete:"):
        assert text in run("quote", board, "--bom", b, "--cpl", c, "--offline", *more, code=cli.NO_PRICE)


def test_pool_before_price_break_and_loss(tmp_path, p):
    b = tmp_path / "bom.csv"
    b.write_text("part,designator,side,dnp\nC1,R1,top,\nc1,R2,top,\nC1,R3,bottom,\nC1,R4,bottom,yes\n")
    db = PartDB(tmp_path / "parts.json", offline=True)
    db.data["C1"] = dict(lcsc="C1", type="extended", jlc_detail=True, jlc_loss=3,
                         jlc_ladder=[[1, 1], [20, .5]], std_only=True, xray=True)
    job = {"pcba": {"bom": b.name}}
    _, _, aq, st = _job_quotes(job, tmp_path, p, 5, db)
    assert len(st.lines) == 1 and st.lines[0].buy == 21 and st.parts_cost == 10.5
    assert st.tier == "standard" and st.sides == 2 and aq.items()["xray"] > 0


def test_count_each_placement_and_reject_duplicates(tmp_path, p):
    f = tmp_path / "bom.csv"
    f.write_text('part,designator,unit_price\nfoo,"U1,U2",1\n')
    st = bom.analyze(f, 5, p, pads_by_ref={"U1": 7, "U2": 8})
    assert st.smt_joints == 15
    f.write_text("part,designator\nfoo,U1\nbar,U1\n")
    with pytest.raises(ValueError, match="duplicate BOM"):
        bom.analyze(f, 5, p)


def test_measured_billing_and_explicit_override(tmp_path, p):
    f = tmp_path / "bom.csv"
    f.write_text("part,designator\nC266619,J1\n")
    assert bom.analyze(f, 5, p, pads_by_ref={"J1": 13}).smt_joints == 14
    assert bom.analyze(f, 5, p, joints_override={"C266619": 12}).smt_joints == 12


def test_panel_bom_counted_once(production, monkeypatch, p):
    board, b, c = production
    from jlcq.detect import Report
    report = Report(spec=dict(size="40x30", panel="customer", panel_boards=2, layers=2, finish="hasl_lead_free"))
    monkeypatch.setattr("jlcq.jobs._detect_files", lambda paths: report)
    job = {"pcb": {"gerbers": board.name}, "pcba": {"bom": b.name, "cpl": c.name}}
    pcb, _, _, st = _job_quotes(job, board.parent, p, None)
    assert pcb.qty == 5 and st.lines[0].buy == 5
    job["pcb"]["panel_x"] = 2
    _, _, _, st = _job_quotes(job, board.parent, p, None)
    assert st.lines[0].buy == 10
