"""Arithmetic in Gerber aperture macros."""
import time

import pytest

from jlcq.gerbers import parse_gerber


def macro_size(macro, params=""):
    s, = parse_gerber(f"%FSLAX46Y46*%\n%MOMM*%\n%AMM*{macro}*%\n%ADD10M{params}*%\nD10*\nX5000000Y5000000D03*\nM02*\n")
    return round(s.w, 4), round(s.h, 4)


def test_macro_arithmetic():
    assert macro_size("0 comment*0also a comment*21,1,$1+$1,($2-0.5)x2/4,0,0,0", ",0.6X2.5") == (1.2, 1)
    assert macro_size("$3=$1x-2+4*1,1,$3,0,0", ",1") == (2, 2)
    assert macro_size("1,1,$1X.5+$9,,", ",3") == (1.5, 1.5)            # $9 is not set, two fields are empty
    assert macro_size("21,1,2,1.5E0,1e-05,-2.5e-06,0") == (2, 1.5)     # not in the Gerber format, but written by scripts


@pytest.mark.parametrize("bad", [
    "[c for c in ().__class__.__base__.__subclasses__()][0]", "__import__('os').system('echo')",
    "9xx9xx9xx9", "(" * 5000 + "1" + ")" * 5000, "(1", "1)", "1 2", "9" * 400, "1e999", "1e"])
def test_macro_expression_is_never_code(bad):
    t = time.monotonic()
    with pytest.raises(ValueError, match="aperture macro expression"):
        macro_size(f"1,1,{bad.replace('*', 'x')},0,0")
    assert time.monotonic() - t < 1
