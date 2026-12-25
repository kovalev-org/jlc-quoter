"""Bad input ends in one clear message, on the command line and from the local server."""
import io
import json
import socket
import threading
import time
import zipfile
from base64 import b64encode
from http.client import HTTPConnection
from pathlib import Path

import pytest

from jlcq import cli, reports
from jlcq.jobs import _job_quotes
from jlcq.model import PcbSpec
from jlcq.web import serve


def encrypted_zip(name="board.gtl"):
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w") as z:
        z.writestr(name, "x")
    raw = bytearray(raw.getvalue())
    raw[6] |= 1                                    # the "encrypted" flag, in both headers
    raw[raw.find(b"PK\x01\x02") + 8] |= 1
    return bytes(raw)


def test_setting_needs_a_value():
    with pytest.raises(SystemExit, match="expected KEY=VAL, got edge_plating"):
        cli.main(["pcb", "-s", "edge_plating"])


def test_user_mistakes_end_in_one_error_line(tmp_path):
    locked = tmp_path / "locked.zip"
    locked.write_bytes(encrypted_zip())
    with pytest.raises(SystemExit, match="error: .*password"):
        cli.main(["quote", str(locked), "--offline"])
    damaged = tmp_path / "damaged.zip"
    with zipfile.ZipFile(damaged, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("board.gtl", "x")
    raw = bytearray(damaged.read_bytes())
    raw[30 + len("board.gtl")] = 0xff              # first byte of the compressed data
    damaged.write_bytes(raw)
    with pytest.raises(SystemExit, match="error: .*decompressing"):
        cli.main(["quote", str(damaged), "--offline"])
    model = tmp_path / "part.3mf"
    model.write_bytes(encrypted_zip("3D/3dmodel.model"))
    for quantity in "1", "1,10":
        with pytest.raises(SystemExit, match="error: part.3mf: .*password"):
            cli.main(["print", str(model), "-q", quantity])
    (tmp_path / "order.toml").write_text("[[print]]\nvolume_cm3 = 1\n")
    for command, why in (("print", "gone.stl"), "file not found: .*gone.stl"), (("quote", "part.stl"), "use `jlcq print part.stl`"), (
            ("check", "gone"), "gone not found. .* git clone"), (("quote", "order.toml", "-s", "print.qty=3"), "changed in the order file"):
        with pytest.raises(SystemExit, match="error: .*" + why):
            cli.main([command[0], str(tmp_path / command[1]), *command[2:]])
    for wrong, why in (("qty=abc", "qty must be a number, not 'abc'"), ("qty=0", "qty must be positive"),
                       ("qty=-5", "qty can't be negative"), ("qty=inf", "qty can't be .* infinite")):
        with pytest.raises(SystemExit, match="error: " + why):
            cli.main(["pcb", "-s", wrong])
        with pytest.raises(SystemExit, match="error: " + why):
            cli.main(["quote", str(Path(__file__).parent / "data/plain2-gerbers.zip"), "-s", "pcba." + wrong])
    text = tmp_path / "text.zip"
    text.write_text("no ZIP")
    for command in ("quote", "report"):
        with pytest.raises(SystemExit, match="error: .*not a zip file"):
            cli.main([command, str(text)])
    with pytest.raises(SystemExit, match="error: .*nosuch.toml"):
        cli.main(["--params", "nosuch.toml", "pcb"])


def test_bad_pcb_values():
    for bad in ({"size": "100"}, {"size": "axb"}, {"size": "0x50"}, {"qty": 0}, {"panel_x": 0}, {"designs": -1}, {"finish": 5},
                {"qty": "abc"}, {"width_mm": True}):
        with pytest.raises(ValueError):
            PcbSpec.from_dict(bad)
    assert PcbSpec.from_dict({"finish": "ENIG"}).finish == "enig"


def test_job_sections_are_checked(tmp_path, p):
    for bad in ({}, {"pcb": {}}, {"pbc": {"qty": 5}}):
        with pytest.raises(ValueError):
            _job_quotes(bad, tmp_path, p, None)


def test_detect_without_outline_prints_no_price(tmp_path, capsys):
    with zipfile.ZipFile(tmp_path / "b.zip", "w") as z:
        for name in ("b.gtl", "b.gbl"):
            z.writestr(name, "%FSLAX46Y46*%\n%MOMM*%\n%ADD10C,1*%\nD10*\nX0Y0D03*\nM02*\n")
    with pytest.raises(SystemExit, match="No board dimensions"):
        cli.main(["detect", str(tmp_path / "b.zip"), "-q", "5"])
    assert "TOTAL" not in capsys.readouterr().out


def test_server_answers_every_error(monkeypatch, p):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    threading.Thread(target=serve, args=(p, port), daemon=True).start()

    def post(body, path="/agent", headers={"Content-Type": "application/json"}):
        for _ in range(50):
            conn = HTTPConnection("127.0.0.1", port, timeout=60)
            try:
                conn.request("POST", path, body, headers)
                break
            except ConnectionRefusedError:    # the server is still starting
                time.sleep(.1)
        res = conn.getresponse()
        return res.status, json.loads(res.read())

    status, answer = post(json.dumps({"files": {"gerbers": b64encode(encrypted_zip()).decode()}}))
    assert status == 400 and "password" in answer["error"]
    large = b"v 1 1 1\n#" + b" " * (32 * 2 ** 20)
    assert post(large) == (400, {"error": "Upload less than 24 MB of files."})
    model = {"Content-Type": "application/octet-stream", "Origin": f"http://127.0.0.1:{port}"}        # may be larger
    assert post(large, "/measure?name=a%20b.obj", model) == (400, {"error": "a b.obj: no triangles in the file"})
    status, answer = post(b"v 0 0 0\nv 30 0 0\nv 0 30 0\nv 0 0 30\nf 1 3 2\nf 1 2 4\nf 1 4 3\nf 2 3 4\n", "/measure?name=a.obj", model)
    assert (status, answer["name"], answer["volume_cm3"]) == (200, "a.obj", 4.5)

    def broken(ws, data):
        raise AttributeError("unexpected")
    monkeypatch.setattr(reports, "analyze", broken)
    status, answer = post("{}")
    assert status == 500 and "unexpected" in answer["error"]
