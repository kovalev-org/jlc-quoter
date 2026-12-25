"""Price-break tables and the cost of parts given for the whole order."""
from pathlib import Path

import pytest

from jlcq import cli
from jlcq.jobs import _job_quotes

BOARD = str(Path(__file__).parent / "data/plain2-gerbers.zip")


def test_pcb_table_matches_single_quote(run):
    panel = ["pcb", "-s", "size=20x20", "-s", "panel=jlc", "-s", "panel_x=2", "-s", "panel_y=2"]
    total, each = next(line for line in run(*panel, "-q", 5).splitlines() if "TOTAL" in line).split()[1:]
    assert "PCB 2L 100x100mm x5" in run("pcb") and "PCB 2L 100x100mm x10" in run("pcb", "-q", 10)
    head, row = [line.split() for line in run(*panel, "-q", "5,10").splitlines()[:2]]
    assert head[0] == "panels" and run("pcb", "-q", "5,10").split()[0] == "qty"
    assert run("pcb", "-s", "panel=customer", "-q", "5,10").split()[0] == "panels"
    assert row == ["5", total, each.removeprefix("$").removesuffix("/board")]
    assert float(row[2]) == pytest.approx(float(total) / 20)


@pytest.mark.parametrize("args, warning, code", [
    (["pcb", "-s", "finish=gold"], "unknown finish 'gold'", cli.NO_PRICE),
    (["pcb", "-s", "press_fit=true"], "JLC doesn't offer press fit on 2-layer boards", cli.NO_PRICE),
    (["quote", BOARD, "-s", "pcb.finish=gold"], "unknown finish 'gold'", cli.NO_PRICE),
    (["pcb", "-s", "layers=4", "-s", "min_trace_mm=0.08"], "JLC adds 20%", 0),
])
def test_tables_print_each_warning_once(run, args, warning, code):
    out = run(*args, "-q", "5,10", code=code)
    assert out.count(warning) == 1
    assert out.index("    10 ") < out.index(warning)


def test_mistakes_that_have_nothing_to_do_with_the_quantity_end_the_table(run):
    run("pcb", "-s", "foo=1", "-s", "finsh=enig", "-q", "5,10", code="error: unknown option finsh (did you mean finish?), foo")
    run("pcb", "-q", "5,ten", code=2)
    with pytest.raises(SystemExit, match="error: no delivery prices for 'XX'"):
        cli.main(["print", "-s", "volume_cm3=1", "--to", "XX", "-q", "1,10"])


def test_table_warns_about_parts(run, tmp_path):
    bom = tmp_path / "bom.csv"
    bom.write_text("part,qty,type\nconnector,1,basic\n")
    out = run("quote", BOARD, "--bom", bom, "--offline", "-q", "5,10", code=cli.NO_PRICE)
    assert out.count("incomplete:") == 2 and out.count("connector: no price") == 1


def test_quantity_scales_parts_cost(tmp_path, p):
    job = {"pcb": {"size": "80x80", "qty": 5}, "pcba": {"smt_joints": 10, "parts_cost": 4.0, "extra_smt_joints": 20}}
    a = _job_quotes(job, tmp_path, p, 10)[2].items()
    assert a["parts"] == 8.0 and a["smt"] == pytest.approx((10 * 10 + 20) * 0.0017)
    del job["pcb"]["qty"]                               # for no quantity of its own: the amount stays as given
    assert _job_quotes(job, tmp_path, p, 100)[2].items()["parts"] == 4.0
