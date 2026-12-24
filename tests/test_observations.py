"""The recorded JLC quotes in observations/, priced with the rates of their day."""
from pathlib import Path

from jlcq import calibrate as C, params as P


def test_every_recorded_price():
    """Every number JLC showed, priced with the rates of its day. Two cents: packing of panels with rails all round.
    One order is a known miss: JLC's Economic price for it is $22 lower than the model's (see params.toml)."""
    obs = C.load_observations([Path(__file__).parent.parent / "observations"])
    rows = C.residuals(obs, P.plain(P.load()))
    assert len(rows) > 4400
    off = [(o.name, k, round(got - seen, 2)) for o, k, seen, got in rows if abs(seen - got) > 0.0201]
    assert off == [("ext rp2040mc stan 5", "handling", 22.17), ("ext rp2040mc stan 5", "total", 22.17)]
    assert sum(abs(seen - got) > 0.0049 for _, _, seen, got in rows) < 20
