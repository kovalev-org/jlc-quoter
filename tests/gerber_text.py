"""Helpers for tests that write their own production files."""
import zipfile

import pytest

from jlcq.detect import detect, pcb_fields

HEAD = "%FSLAX46Y46*%\n%MOMM*%\n%LPD*%\nG01*\n"


def rect(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]


def xy(x, y):
    return f"X{round(x * 1e6)}Y{round(y * 1e6)}"


def line(pts, d=10):
    return f"D{d}*\n{xy(*pts[0])}D02*\n" + "".join(f"{xy(*p)}D01*\n" for p in pts[1:])


def flash(pts, d=10):
    return f"D{d}*\n" + "".join(f"{xy(*p)}D03*\n" for p in pts)


def region(pts):
    return "G36*\n" + line(pts).split("\n", 1)[1] + "G37*\n"


def gerber(body, *apertures, macros=""):
    """A plain RS-274X file; the apertures become D10, D11, ..."""
    defs = "".join(f"%ADD{10 + i}{a}*%\n" for i, a in enumerate(apertures))
    return HEAD + macros + defs + body + "M02*\n"


OUTLINE = gerber(line(rect(0, 0, 60, 40)), "C,0.1")


@pytest.fixture
def board(tmp_path):
    """board(gtl=..., txt=...) detects a zip of these files. A 60x40 outline and empty copper are the defaults."""
    def make(names=None, **files):
        files = {**dict(gko=OUTLINE, gtl=gerber("", "C,0.1"), gbl=gerber("", "C,0.1")), **files}
        path = tmp_path / "board.zip"
        with zipfile.ZipFile(path, "w") as z:
            for ext, text in files.items():
                if text is not None:
                    z.writestr(f"b.{ext}", text)
            for name, text in (names or {}).items():
                z.writestr(name, text)
        rep = detect([path])
        rep.fields = pcb_fields(rep)
        return rep
    return make
