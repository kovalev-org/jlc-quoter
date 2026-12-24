"""Joint counts from package names, spare parts, and the assembly probe plan."""
import json
import time
import tomllib

import pytest

from jlcq import bom, params
from jlcq.parts import PartDB, guess_joints


@pytest.fixture(scope="module")
def p():
    return params.plain(params.load())


@pytest.fixture
def analyze(tmp_path, p):
    """analyze(BOM text, boards, part data, cpl=CPL text, **options)"""
    def run(text, boards=5, db=None, cpl=None, **kw):
        (tmp_path / "bom.csv").write_text(text)
        if cpl:
            (tmp_path / "cpl.csv").write_text(cpl)
        return bom.analyze(tmp_path / "bom.csv", boards, p, db, tmp_path / "cpl.csv" if cpl else None, **kw)
    return run


@pytest.fixture
def db(tmp_path):
    """db({code: fields}, **PartDB options) with a cache file"""
    def make(data, **kw):
        f = tmp_path / "parts.json"
        f.write_text(json.dumps({c: dict(dict(lcsc=c, fetched_at=time.time()), **r) for c, r in data.items()}))
        return PartDB(f, **kw)
    return make


@pytest.mark.parametrize("package, joints, guessed", [
    ("0603x4", 8, False), ("0402x4", 8, False), ("0603", 2, False), ("0805x1.2mm", 2, False),
    ("HDR-1x4-2.54", 4, False),                 # C124378: componentPad 12 for 3 pieces [measured]
    ("HDR-2X5", 10, False), ("PinHeader_2x05_P2.54mm_Vertical", 10, False), ("Socket_10x12mm", 2, True),
    ("SOT-89", 3, False), ("SOT-89-5", 5, False), ("SOT-23-5", 5, False), ("SOT-323", 3, False),
    ("SC-59", 3, False), ("SOT-25", 5, False), ("SOT-26", 6, False), ("SOT-223-3", 4, False), ("SOT-223-6", 6, False),
    ("SOT223", 4, False), ("SOT353-1", 5, False), ("SOT-25_Handsoldering", 5, False), ("SC-88A", 5, False),
    ("LED0603", 2, False), ("LED_0603_1608Metric", 2, False), ("LED_WS2812B_PLCC4_5.0x5.0mm_P3.2mm", 2, True),
    ("TSSOP-16-1EP_4.4x5mm_P0.65mm", 17, False), ("SOP-8-EP", 9, False), ("QFN-32-1EP_5x5mm_P0.5mm", 33, False),
    ("LED_SMD:LED_0603_1608Metric", 2, False), ("Package_TO_SOT_SMD:SOT-23-5", 5, False),      # with KiCad's library name
    ("Connector_IDC:IDC-Header_2x08_P2.54mm_Vertical", 16, False), ("IDC-Header_2x08-1MP_P2.54mm_Latch_Vertical", 16, True),
])
def test_guess_joints_names(package, joints, guessed):
    assert guess_joints(package) == (joints, guessed)


@pytest.mark.parametrize("code, need, bought", [
    # calcQuantity in observations/raw/jlc-pcba-*.json, Standard
    ("C25804", 200, 210), ("C25804", 5000, 5010), ("C25804", 6000, 6012), ("C25804", 7600, 7615), ("C25804", 10000, 10020),
    ("C25804", 45000, 45090), ("C25804", 100000, 100200), ("C25804", 200000, 200400),
    ("C1525", 100, 115), ("C1525", 5000, 5015), ("C1525", 10000, 10015), ("C1525", 20000, 20035),
    ("C2040", 1000, 1000),
])
def test_recorded_spares(analyze, db, p, code, need, bought):
    detail = dict(jlc_detail=True, jlc_price=1)
    data = {"C25804": dict(type="basic", package="0603", jlc_loss=10, jlc_least=20, **detail),
            "C1525": dict(type="basic", package="0402", jlc_loss=15, jlc_least=20, **detail),
            "C2040": dict(type="extended", package="LQFN-56(7x7)", jlc_loss=0, **detail)}
    for with_detail in (True, False):
        data[code]["jlc_detail"] = with_detail
        line, = analyze(f"part,qty\n{code},{need}\n", boards=1, db=db(data, offline=True), tier="standard").lines
        assert line.buy == bought


def test_probe_plan_matches_its_boms(tmp_path, analyze, db):
    """The plan's counts are what the BOM reader finds, so a filled-in plan tests the prices only."""
    from jlcq.boards import BASIC_R, HEADER, generate
    data = {c: dict(type="basic", package="0603", jlc_detail=True, jlc_loss=10, jlc_least=20) for c, _ in BASIC_R}
    data[HEADER[0]] = dict(type="extended", package="Plugin", tht=True, pins=10)
    generate(tmp_path, [2], "pcba")
    for q in tomllib.loads((tmp_path / "plan-pcba.toml").read_text())["quote"]:
        spec = q["spec"]["pcba"]
        files = [(tmp_path / q["gerber"].replace(".zip", f"_{kind}.csv")).read_text() for kind in ("bom", "cpl")]
        st = analyze(files[0], spec["qty"], db(data, offline=True), cpl=files[1], tier=spec["tier"])
        for key in ("smt_joints", "extra_smt_joints", "tht_joints", "extra_tht_joints", "unique_basic", "unique_extended", "sides"):
            assert getattr(st, key) == spec.get(key, 1 if key == "sides" else 0), (q["name"], key)
