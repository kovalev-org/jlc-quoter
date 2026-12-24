"""Addressing, fitting and saving single parameters."""
import copy

import pytest

from jlcq import cli, params as P


@pytest.fixture
def p():
    return P.plain(P.load())


def test_params_with_dots_in_keys(p):
    path = next(k for k in P.match(p, ["pcb.options.min_via.*.fixed", "pcb.options.min_via.*.per_m2"]))
    q = copy.deepcopy(p)
    P.set_(q, path, 123.0)
    assert P.get(q, path) == 123.0 and P.get(p, path) != 123.0
    assert P.match(p, [path]) == [path]
    assert len(P.match(p, ["pcb.options.thickness.2.0.by_regime.*.rate_add"])) == 2


def test_calibrate_writes_small_rates(tmp_path, monkeypatch):
    monkeypatch.setattr(cli.C, "fit", lambda obs, p, paths: (p, {k: 3.1e-05 for k in paths}, 0, 0))
    copy, quotes = tmp_path / "params.toml", tmp_path / "quotes.toml"
    P.save(P.load(), copy)
    quotes.write_text("[[quote]]\nspec = { qty = 5 }\nobserved = { total = 4 }\n")
    cli.main(["--params", str(copy), "calibrate", str(quotes), "-f", "pcb.designs.per_extra_design", "--write"])
    assert P.get(P.load(copy), "pcb.designs.per_extra_design") == 3.1e-05


def test_calibrate_help_example_matches_params(capsys):
    with pytest.raises(SystemExit):
        cli.main(["calibrate", "--help"])
    example = capsys.readouterr().out.split("e.g. '")[1].split("'")[0]
    assert P.match(P.plain(P.load()), [example])
