"""Edge rails that JLC adds to a board for Standard assembly."""
import pytest

from jlcq import params as P
from jlcq.jobs import _job_quotes


@pytest.fixture
def p():
    return P.plain(P.load())


def test_board_size_with_rails(p, tmp_path):
    def size(w_h, **k):
        job = {"pcb": {"size": w_h, "qty": 5, **k}, "pcba": {"tier": "standard", "smt_joints": 10, "edge_rails": True}}
        pcb = _job_quotes(job, tmp_path, p, None)[0]
        return pcb.unit_w_mm, pcb.unit_h_mm
    assert size("40x30") == (70, 70) and size("66x66") == (76, 76) and size("100x50") == (100, 70)
    assert size("100x80") == (100, 90) and size("80x100") == (90, 100)
    assert size("50x50", panel="jlc", panel_x=2, panel_y=1) == (100, 60)


def test_rails_of_a_job(p, tmp_path):
    def quote(pcb=None, **a):
        job = {"pcb": {"size": "100x95", "qty": 5, "finish": "hasl_lead_free", **(pcb or {})}, "pcba": {"smt_joints": 10, **a}}
        spec, pq, aq, _ = _job_quotes(job, tmp_path, p, None)
        return spec, aq.tier, pq.warnings + aq.warnings
    spec, tier, notes = quote(edge_rails=True)                       # Economic needs no rails
    assert (spec.height_mm, tier) == (95, "economic") and any("edge_rails ignored" in n for n in notes)
    assert quote(edge_rails=True, tier="standard")[0].height_mm == 105

    def reminded(pcb=None, **a):
        return any("needs edge rails" in n for n in quote(pcb, tier="standard", **a)[2])
    panel = {"size": "50x50", "panel": "jlc", "panel_x": 2}
    assert reminded() and reminded(panel) and not reminded({**panel, "rails": "y"})
    assert not reminded(edge_rails=False) and not reminded(edge_rails=True)
