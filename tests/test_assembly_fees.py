"""Assembly fees read off JLC's quotes of 2026-12-24."""
import pytest

from jlcq import calibrate as C, params as P
from jlcq.model import PcbaSpec, PcbSpec, quote_pcba


@pytest.fixture
def p():
    return P.plain(P.load())


PANEL = {"size": "50x50", "finish": "hasl_lead_free", "panel": "jlc"}


@pytest.mark.parametrize("pcb, pcba, seen", [
    ({"size": "70x70", "thickness": 0.8}, dict(qty=100, smt_joints=20, extra_smt_joints=20, parts_cost=1.31),
     dict(packing=0.64, fixtures=41.35, single_board=17.27, total=99.57)),
    ({"size": "70x70"}, dict(qty=5, sides=2, smt_joints=20, extra_smt_joints=40, tht_joints=10, parts_cost=0.48, nitrogen=True),
     dict(manual=0.83, fixtures=16.54, nitrogen=99.58, total=191.37)),
    ({**PANEL, "panel_x": 5, "panel_y": 5, "rails": "both"}, dict(qty=1250, smt_joints=8, extra_smt_joints=20, parts_cost=6.01),
     dict(packing=1.51, large_size=57.89, total=118.01)),
    ({**PANEL, "panel_x": 2, "panel_y": 2, "rails": "x"}, dict(qty=4000, smt_joints=50, extra_smt_joints=400, parts_cost=100.2),
     dict(packing=3.80, single_board=212.22, total=592.27)),
])
def test_recorded_standard_orders(p, pcb, pcba, seen):
    spec = {"pcb": pcb, "pcba": {"tier": "standard", "unique_basic": 1, "nitrogen": False, **pcba}}
    it = C.predict_items(C.Obs("", "pcba", spec, {}, ""), p)
    assert {k: round(it[k], 2) for k in seen} == seen


def test_single_board_minimum(p):
    def fee(qty):
        return quote_pcba(PcbaSpec(tier="standard", qty=qty, smt_joints=20, unique_basic=1,
                                   board_area_cm2=49.0), p).items().get("single_board", 0)
    assert fee(50) == 0 and fee(100) == pytest.approx(0.48 * 100 - 25.75 - 1.55 - 100 * 20 * 0.0017)


def test_standard_fixtures_and_services(p):
    std = dict(tier="standard", qty=5, smt_joints=200, unique_basic=1, board_area_cm2=100.0)
    assert quote_pcba(PcbaSpec(**std, pcb=PcbSpec(thickness=0.8)), p).items()["fixtures"] == 16.54
    assert "fixtures" not in quote_pcba(PcbaSpec(**std, pcb=PcbSpec(thickness=1.0)), p).items()
    it = quote_pcba(PcbaSpec(**std, nitrogen=True, depanel=True, baking=True), p).items()
    assert (it["nitrogen"], it["depanel"], it["baking"]) == (99.41, 3.31, 7.94)
    many = quote_pcba(PcbaSpec(**{**std, "qty": 250}, panel_boards=25, depanel=True), p).items()
    assert many["depanel"] == 9.92      # 10 panels of 25
