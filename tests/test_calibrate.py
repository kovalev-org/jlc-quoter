"""Addressing, fitting and saving single parameters."""
import copy

from jlcq import cli, params as P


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


def test_a_params_file_from_before_the_prints(run, tmp_path, p):
    old = P.load()
    del old["printing"]
    text = P.tomlkit.dumps(old).replace("[pcb]\n", "[pcb]\nspare = { a = 1,\n  b = 2 }\n", 1)       # over two lines, as they had
    assert "b = 2 }" in text
    (tmp_path / "mine.toml").write_text(text)
    assert run("--params", tmp_path / "mine.toml", "pcb") == run("pcb")
    assert P.rates(tmp_path / "mine.toml")["printing"] == p["printing"]


def test_calibrate_help_example_matches_params(run, p):
    example = run("calibrate", "--help").split("e.g. '")[1].split("'")[0]
    assert P.match(p, [example])
