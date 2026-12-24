"""Notes on a bare-board quote. Its prices are checked in test_observations.py."""
from jlcq import params as P
from jlcq.model import PcbSpec, quote_pcb


def test_options_jlc_lacks_and_thin_tracks():
    p = P.plain(P.load())

    def notes(**k):
        return " ".join(quote_pcb(PcbSpec(**k), p).warnings)
    assert "doesn't offer inner_copper_oz 1 on 2-layer" in notes(inner_copper_oz=1) and not notes(layers=4, inner_copper_oz=1)
    assert "doesn't offer min_via 0.2 on 1-layer" in notes(layers=1, min_via="0.2") and not notes(min_via="0.2")
    assert "JLC adds 20%" in notes(layers=4, min_trace_mm=0.08) and "below JLC's limit" in notes(layers=4, min_trace_mm=0.07)
