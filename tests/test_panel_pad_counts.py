"""Pad counts from X2 gerbers: which files and shapes count, and one board of a panel."""
import zipfile

import pytest

from gerber_text import gerber, rect, region
from jlcq import params
from jlcq.jobs import _job_quotes
from jlcq.pads import count_pads


def test_pad_labels_in_combined_header(tmp_path):
    (tmp_path / "b.gtl").write_text("%FSLAX25Y25*MOIN*%\n%ADD10C,0.04*%\nD10*\n%TO.P,J1,1*%\nX100000Y0D03*\n"
                                    "%TO.P,J1,1*%\nX110000Y0D03*\n%TD*%\nM02*\n")
    assert count_pads(tmp_path) == {"J1": 2}          # 0.1 inch apart: two pads of one pin


def pinned(part, name, function="Copper,L1,Top"):
    """An X2 file with the pads of a part, (pin, x, y) each."""
    pads = "".join(f"%TO.P,{name},{pin}*%\nX{round(x * 1e6)}Y{round(y * 1e6)}D03*\n" for pin, x, y in part)
    return (f"%TF.FileFunction,{function}*%\n" if function else "") + gerber("D10*\n" + pads + "%TD*%\n", "R,1X1")


R1, CLIP = [("1", 0, 0), ("2", 2, 0)], [("1", 0, 0), ("1", 5, 0)]


@pytest.mark.parametrize("name, function, counts", [
    ("facemask/b.gtl", "Copper,L1,Top", {"R1": 2}), ("silkscreen-press.gtl", "Copper,L1,Top", {"R1": 2}),
    ("half_mask-F_Cu.gtl", "Copper,L1,Top", {"R1": 2}), ("facemask/b.gtl", "", {"R1": 2}),
    ("b.gts", "Soldermask,Top", {}), ("b-F_Mask.gbr", "", {})])
def test_pads_are_counted_on_copper_files(tmp_path, name, function, counts):
    with zipfile.ZipFile(tmp_path / "b.zip", "w") as z:
        z.writestr(name, pinned(R1, "R1", function=function))
    assert count_pads(tmp_path / "b.zip") == counts


def test_component_copper_that_is_no_pad(tmp_path):
    antenna = "%TO.C,ANT1*%\n" + region(rect(5, 5, 9, 9)) + "%TD*%\n"
    (tmp_path / "b.gtl").write_text(pinned(R1, "ANT1").replace("M02*", antenna + "M02*"))
    assert count_pads(tmp_path) == {"ANT1": 2}


def test_pads_of_a_part_repeated_on_a_panel(tmp_path):
    copies = lambda part, n: [(pin, x + 50 * i, y) for i in range(n) for pin, x, y in part]
    (tmp_path / "b.gtl").write_text(pinned(copies(R1, 4), "R1") + pinned(copies(CLIP, 4), "BT1") + pinned(R1, "R2_3"))
    assert count_pads(tmp_path, 4) == {"R1": 2, "BT1": 2, "R2_3": 2}
    (tmp_path / "b.gtl").write_text(pinned(CLIP, "BT1"))
    assert count_pads(tmp_path) == {"BT1": 2}                      # one board: two pads of one pin


def test_panel_quote_counts_one_board(tmp_path):
    (tmp_path / "bom.csv").write_text("part,designator,type,unit_price\nr,R1,basic,0.01\n")
    twice = R1 + [(pin, x, y + 5) for pin, x, y in R1]                     # a switch: pins 1, 1, 2, 2

    def joints(pads, panel):
        with zipfile.ZipFile(tmp_path / "b.zip", "w") as z:
            z.writestr("b.gtl", pinned(pads, "R1"))
        pcb = dict(layers=2, size="100x80", panel=panel, panel_x=2, qty=5, detect=False)
        job = {"pcb": pcb, "pcba": {"bom": "bom.csv", "gerbers": "b.zip"}}
        stats = _job_quotes(job, tmp_path, params.plain(params.load()), None)[3]
        assert stats.smt_joints == stats.lines[0].joints
        return stats.smt_joints
    assert joints(R1 + [(pin, x + 50, y) for pin, x, y in R1], "customer") == 2
    assert joints(twice, "customer") == 4                                  # on one of the boards only
    assert joints(twice, "jlc") == 4                                       # JLC's panel: the gerbers hold one board
