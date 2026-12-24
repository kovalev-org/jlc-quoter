"""The Gerber dialects that different CAD tools write."""
import re

import pytest

from gerber_text import OUTLINE, board, flash, gerber, line, rect  # noqa: F401 (board is a fixture)


def dialect(text, fmt=(4, 6), inch=False, trailing=False, combined=False, g54=False):
    """The same file with another number format, unit or command style."""
    k, zeros = 25.4 if inch else 1, "T" if trailing else "L"

    def number(v):
        n = f"{round(int(v) / 1e6 / k * 10 ** fmt[1]):0{sum(fmt)}d}"
        return n.rstrip("0") or "0" if trailing else n

    text = re.sub(r"(?m)^X(\d+)Y(\d+)", lambda m: f"X{number(m[1])}Y{number(m[2])}", text)
    text = re.sub(r"(%ADD\d+\w),([\d.X]+)", lambda m: m[1] + "," + "X".join(f"{float(v) / k:.6f}" for v in m[2].split("X")), text)
    digits = f"{fmt[0]}{fmt[1]}"
    head = f"%FS{zeros}AX{digits}Y{digits}*%\n%MO{'IN' if inch else 'MM'}*%\n"
    text = text.replace("%FSLAX46Y46*%\n%MOMM*%\n", head.replace("%\n%", "") if combined else head)
    return re.sub(r"(?m)^D(\d+)\*$", r"G54D\1*", text) if g54 else text


@pytest.mark.parametrize("kw", [
    dict(inch=True, fmt=(2, 5), combined=True), dict(g54=True), dict(trailing=True, fmt=(4, 6)),
    dict(trailing=True, fmt=(3, 3)), dict(trailing=True, fmt=(2, 4), inch=True)], ids=str)
def test_gerber_dialects(board, kw):
    cu = gerber(line([(10, 10), (40, 10)]) + flash([(10, 10)], 11), "C,0.25", "R,1X2")
    f = board(gko=dialect(OUTLINE, **kw), gtl=dialect(cu, **kw), gbl=dialect(cu, **kw)).fields
    assert (f["size"], f["layers"], f["min_trace_mm"]) == ("60x40", 2, 0.25)


def test_unit_before_the_format(board):
    text = dialect(OUTLINE, (2, 5), inch=True).replace("%FSLAX25Y25*%\n%MOIN*%", "%MOIN*FSLAX25Y25*%")
    assert board(gko=text).fields["size"] == "60x40"


def test_lone_percent_signs_in_comments(board):
    """Eagle 9 writes X2 attributes as comments: G04 #@! %TF.Part,Single*"""
    text = "G04 #@! %TF.Part,Single*\nG04 #@! %TF.FileFunction,Profile,NP*\nG04 #@! %TF.FilePolarity,Positive*\n" + OUTLINE
    assert board({"profile.gbr": text}, gko=None).fields["size"] == "60x40"


def test_step_and_repeat(board):
    one = line(rect(0, 0, 60, 40))
    step = lambda cmd: board(gko=gerber(cmd + one + "%SR*%\n", "C,0.1")).fields["size"]
    assert step("%SRX2Y2I60.0J40.0*%\n") == "120x80"
    assert step("%SRY2J40.0*%\n") == "60x80"
    assert step("%SRX1Y1I0J0*%\n") == step("%SRX1.0Y1.0I0J0*%\n") == "60x40"
    with pytest.raises(ValueError, match="b.gko: step and repeat"):
        step("%SRX99999Y99999I1J1*%\n")


def test_track_function_belongs_to_its_aperture(board):
    cu = gerber(line([(10, 10), (30, 10)]) + flash([(10, 10)], 11), "C,0.08", "C,0.6") \
        .replace("%ADD10", "%TA.AperFunction,Conductor*%\n%ADD10").replace("%ADD11", "%TA.AperFunction,ViaPad*%\n%ADD11")
    assert board(gtl=cu, gbl=cu).fields["min_trace_mm"] == 0.08


def test_layer_files_by_name(board):
    empty = gerber("", "C,0.1")
    assert board({"b.ly2": empty, "b.ly15": empty}).fields["layers"] == 4                 # Eagle's inner layers
    rep = board({"TOP.art": empty, "GND.art": empty}, gtl=None, gbl=None)                 # free names (Allegro)
    assert any("set pcb.layers" in w for w in rep.warnings)
