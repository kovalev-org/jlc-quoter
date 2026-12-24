"""scripts/jlc_to_obs.py: captured quote-page rows into observations."""
import json
import runpy
import tomllib
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / "scripts" / "jlc_to_obs.py"


def convert(tmp_path, rows, name="raw-2026-12-08.json"):
    src, dst = tmp_path / name, tmp_path / "out.toml"
    src.write_text(json.dumps(rows))
    runpy.run_path(str(SCRIPT))["main"](str(src), str(dst))
    return tomllib.loads(dst.read_text())["quote"] if "[[quote]]" in dst.read_text() else []


def row(qty, total, money, via="Tented", layers=2, **spec):
    sp = {"layers": layers, "size": "120x100", "qty": qty, "finish": "HASL(with lead)", **spec}
    return {"sp": sp, "r": {"echo": [layers, "120x100", qty, "HASL(with lead)", 1.6, "Green", 1, "1"],
                            "via": via, "m": money, "total": total}}


def test_automatic_confirmation(tmp_path):
    """JLC adds the $1.05 above $300. It goes when only a build-time charge lifted the order over that."""
    lines = {"projectMoney": 8, "stencilMoney": 240.0, "svc.CPF": 1.05}
    q = convert(tmp_path, [row(200, 349.05, {**lines, "achieveMoney": 100.0})])[0]
    assert q["observed"]["total"] == 248.0 and "opt.confirm_production_file" not in q["observed"]
    q = convert(tmp_path, [row(200, 401.05, {**lines, "stencilMoney": 392.0})])[0]
    assert q["observed"]["total"] == 401.05 and q["observed"]["opt.confirm_production_file"] == 1.05


def test_date_and_unknown_input(tmp_path):
    ok = row(5, 9.8, {"projectMoney": 4, "stencilMoney": 5.8})
    assert [q["date"] for q in convert(tmp_path, [ok, row(10, 20, {}, via="Something new")])] == ["2026-12-08"]
    for rows, name in (({"res": []}, "raw-2026-12-11.json"), ([ok], "raw.json")):
        with pytest.raises(SystemExit):
            convert(tmp_path, rows, name)
