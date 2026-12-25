"""The recorded JLC quotes in observations/, priced with the rates of their day."""
from pathlib import Path

from jlcq import calibrate as C

FOLDER = Path(__file__).parent.parent / "observations"


def test_every_recorded_board_price(p):
    """Every number JLC showed, priced with the rates of its day. Two cents: packing of panels with rails all round.
    One order is a known miss: JLC's Economic price for it is $22 lower than the model's (see params.toml)."""
    obs = C.load_observations([f for f in FOLDER.glob("*.toml") if not f.name.startswith("print")])
    rows = C.residuals(obs, p)
    assert len(rows) > 4400
    off = [(o.name, k, round(got - seen, 2)) for o, k, seen, got in rows if abs(seen - got) > 0.0201]
    assert off == [("ext rp2040mc stan 5", "handling", 22.17), ("ext rp2040mc stan 5", "total", 22.17)]
    assert sum(abs(seen - got) > 0.0049 for _, _, seen, got in rows) < 20


def test_every_recorded_print_price(p):
    """JLC3DP's form to the cent and the hour, also on the readings that no rule was made from."""
    technology = {k: m["technology"] for k, m in p["printing"]["materials"].items()}
    for name, at_least in ("print-2026-12-25.toml", 2000), ("print-holdout-2026-12-25.toml", 300):
        obs = C.load_observations([FOLDER / name])
        assert len(obs) > at_least and {technology[o.spec["material"]] for o in obs} == set(p["printing"]["technologies"])
        assert not [(o.name, k, seen, got) for o, k, seen, got in C.residuals(obs, p) if abs(seen - got) > 0.0049]
