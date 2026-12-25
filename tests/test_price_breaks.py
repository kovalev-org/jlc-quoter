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
    row = run(*panel, "-q", "5,10").splitlines()[1].split()
    assert row == ["5", total, each.removeprefix("$").removesuffix("/board")]
    assert float(row[2]) == pytest.approx(float(total) / 20)


@pytest.mark.parametrize("args, warning, code", [
    (["pcb", "-s", "finish=gold"], "unknown finish 'gold'", 0),
    (["pcb", "-s", "press_fit=true"], "JLC doesn't offer press fit on 2-layer boards", cli.NO_PRICE),
    (["quote", BOARD, "-s", "pcb.finish=gold"], "unknown finish 'gold'", 0),
])
def test_tables_print_each_warning_once(run, args, warning, code):
    out = run(*args, "-q", "5,10", code=code)
    assert out.count(warning) == 1
    assert out.index("    10 ") < out.index(warning)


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
