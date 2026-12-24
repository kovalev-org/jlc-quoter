"""Which orders JLC takes in Economic, and what Standard costs next to it."""
import zipfile

import pytest

from jlcq import cli, model as M, params as P
from jlcq.jobs import _job_quotes
from jlcq.model import PcbaSpec, PcbSpec, quote_pcba
from jlcq.web import Workspace


@pytest.fixture
def p():
    return P.plain(P.load())


@pytest.fixture
def ws(tmp_path, p):
    return Workspace(tmp_path, p)


@pytest.fixture
def run(capsys):
    def run(*args):
        cli.main([str(a) for a in args])
        return capsys.readouterr().out
    return run


def order(ws):
    return dict(pcb=dict(ws.schema["pcb"], layers=4, width_mm=80, height_mm=60, finish="enig", qty=10),
                pcba=dict(ws.schema["pcba"], **ws.schema["sample"], parts_cost=3.65), enabled=True)


def test_what_economic_takes(p):
    def refusal(units=5, **k):
        return M.economic_refusal(PcbaSpec(qty=units, pcb=PcbSpec(**{"width_mm": 70, "height_mm": 70, "finish": "hasl_lead_free", **k})), p)
    assert refusal() == refusal(50) == refusal(thickness=1.0) == refusal(color="blue") == ""
    for no in (dict(units=51), dict(units=40, thickness=1.0), dict(units=40, color="blue"), dict(layers=1),
               dict(outer_copper_oz=2), dict(castellated=True), dict(gold_fingers=True), dict(edge_plating=True),
               dict(color="black", finish="enig"), dict(color="white"), dict(thickness=1.0, finish="enig"),
               dict(panel="jlc", panel_x=2, panel_y=2)):
        assert refusal(**no), no
    assert refusal(1) == ""                # one board is too few for either tier, so that decides nothing
    assert any("at least 2" in w for w in quote_pcba(PcbaSpec(qty=1, smt_joints=10), p).warnings)
    panels = PcbaSpec(tier="economic", qty=200, panel_boards=4, smt_joints=10)               # 50 panels
    assert not M.economic_refusal(panels, p) and M.economic_refusal(PcbaSpec(qty=51, smt_joints=10), p)
    q = quote_pcba(PcbaSpec(tier="economic", qty=100, smt_joints=10), p)      # still priced, with a warning
    assert q.total > 0 and any("doesn't offer Economic" in w for w in q.warnings)


def test_handling_fee(p):
    """Standard costs at least $15.04 more than Economic would, where Economic is possible (10 extended parts)."""
    def order(**k):
        return quote_pcba(PcbaSpec(**{"tier": "standard", "qty": 5, "smt_joints": 20, "unique_extended": 10,
                                      "board_area_cm2": 49.0, **k}), p)
    assert order().items()["handling"] == 5.71
    assert order(confirm_placement=True, baking=True).items()["handling"] == 5.71    # extras don't count
    assert "handling" not in order(qty=51).items()
    assert "handling" not in order(pcb=PcbSpec(layers=1)).items()
    assert "handling" not in order(unique_extended=0, unique_basic=10).items()


def test_tier_of_a_job(p, tmp_path):
    def tier(pcb=None, **a):
        job = {"pcb": {"size": "100x95", "qty": 5, "finish": "hasl_lead_free", **(pcb or {})}, "pcba": {"smt_joints": 10, **a}}
        return _job_quotes(job, tmp_path, p, None)[2].tier
    assert tier() == "economic" and tier(sides=2) == "standard" and tier({"qty": 100}) == "standard"
    (tmp_path / "b.csv").write_text("part,designator,type,joints,unit_price\nr,R1,basic,2,0.01\n")
    assert tier(bom="b.csv") == "economic" and tier(bom="b.csv", sides=2) == "standard"


def test_finish_assumed_for_assembly(p, tmp_path):
    head = "%FSLAX46Y46*%\n%MOMM*%\n%ADD10C,0.1*%\nD10*\n"
    corners = ("X0Y0D02", "X60000000Y0D01", "X60000000Y40000000D01", "X0Y40000000D01", "X0Y0D01")
    with zipfile.ZipFile(tmp_path / "board.zip", "w") as z:        # 60x40 mm, no file names a finish
        z.writestr("b.gko", head + "".join(f"{c}*\n" for c in corners) + "M02*\n")
        for copper in ("b.gtl", "b.gbl"):
            z.writestr(copper, head + "M02*\n")
    (tmp_path / "bom.csv").write_text("part,designator,type,joints,unit_price\nr,R1,basic,2,0.01\n")
    for color, finish in (("green", "hasl_lead_free"), ("Red", "hasl_leaded"), ("yellow", "hasl_lead_free")):
        job = {"pcb": {"gerbers": "board.zip", "color": color}, "pcba": {"bom": "bom.csv"}}
        spec, _, aq, _ = _job_quotes(job, tmp_path, p, None)
        assert (spec.finish, aq.tier) == (finish, "standard" if color == "yellow" else "economic")


def test_auto_tier_is_shown_as_the_tier_priced(run, tmp_path):
    job = tmp_path / "job.toml"
    job.write_text('[pcb]\nsize = "80x60"\n[pcba]\ntier = "auto"\nsmt_joints = 50\n')
    assert "== Assembly (economic) x5" in run("quote", job)
    rows = run("quote", job, "-q", "5,100").splitlines()[1:3]
    assert [row.split()[-3] for row in rows] == ["economic", "standard"]


def test_known_restriction_leaves_other_options_open(ws):
    data = dict(order(ws), enabled=False)
    data["pcb"].update(layers=2, press_fit=True)
    assert any("doesn't offer press fit" in w for w in ws.calculate(data)["warnings"])
    finish = {r["value"]: r["total"] for r in ws.alternatives(dict(data, key="finish"))}
    assert all(finish.values())
    layers = {r["value"]: r["total"] for r in ws.alternatives(dict(data, key="layers"))}
    assert layers[1] is None and layers[4] > 0


def test_choices_stay_when_economic_is_refused_anyway(ws):
    data = order(ws)
    data["pcb"]["qty"], data["pcba"]["tier"] = 100, "economic"
    colors = {r["value"]: r["total"] for r in ws.alternatives(dict(data, key="color"))}
    assert colors["green"] and colors["black"]


def test_refused_quantities_have_no_price(ws):
    from jlcq.reports import analyze
    data = order(ws)
    data["pcba"]["tier"] = "economic"
    for breaks in (ws.quote(data)["breaks"], analyze(ws, {"example": True, "assembly": "economic"})["breaks"]):
        assert breaks[10] and breaks[100] is None
    data["pcb"]["qty"] = 100                                         # refused as it stands: compare all the same
    assert ws.quote(data)["breaks"][100] and "tier" in ws.quote(data)["refused"]
