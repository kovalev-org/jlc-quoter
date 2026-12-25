"""What several test files need: the prices, the command line, BOM files with part data, and the browser app's workspace."""
import json
import time

import pytest

from jlcq import bom, cli, params
from jlcq.parts import PartDB
from jlcq.web import Workspace


@pytest.fixture
def p():
    return params.rates()


@pytest.fixture
def run(capsys):
    """run("pcb", "-q", 5, code=0) is what the command prints"""
    def run(*args, code=0):
        ended = 0
        try:
            cli.main([str(a) for a in args])
        except SystemExit as stop:
            ended = stop.code
        assert ended == code
        return capsys.readouterr().out
    return run


@pytest.fixture
def analyze(tmp_path, p):
    """analyze(BOM text or bytes, boards, part data, cpl=CPL text, **options)"""
    def run(text, boards=5, db=None, cpl=None, **kw):
        f = tmp_path / "bom.csv"
        f.write_bytes(text if isinstance(text, bytes) else text.encode())
        if cpl:
            (tmp_path / "cpl.csv").write_text(cpl)
        return bom.analyze(f, boards, p, db, tmp_path / "cpl.csv" if cpl else None, **kw)
    return run


@pytest.fixture
def db(tmp_path):
    """db({code: fields}, **PartDB options) with a cache file"""
    def make(data, **kw):
        f = tmp_path / "parts.json"
        f.write_text(json.dumps({c: dict(dict(lcsc=c, fetched_at=time.time()), **r) for c, r in data.items()}))
        return PartDB(f, **kw)
    return make


@pytest.fixture
def ws(tmp_path, p):
    return Workspace(tmp_path, p)


@pytest.fixture
def order(ws):
    """Ten assembled boards, as the workspace takes them"""
    return dict(pcb=dict(ws.schema["pcb"], layers=4, width_mm=80, height_mm=60, finish="enig", qty=10),
                pcba=dict(ws.schema["pcba"], **ws.schema["sample"], parts_cost=3.65), enabled=True)
