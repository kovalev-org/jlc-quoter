import os
import subprocess
import sys
from pathlib import Path


def test_make_test_boards_uses_kicad_cli_on_the_path(tmp_path):
    (tmp_path / "scripts").mkdir()
    script = tmp_path / "scripts" / "make_test_boards.py"
    script.write_text((Path(__file__).parents[1] / "scripts" / script.name).read_text())
    cli = tmp_path / "kicad-cli"
    cli.write_text('#!/bin/sh\necho "$1 $2 $3" >> "$0.log"\nexit 1\n')
    cli.chmod(0o755)
    env = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "TMPDIR": str(tmp_path)}
    subprocess.run([sys.executable, script], env=env, capture_output=True)
    assert (tmp_path / "kicad-cli.log").read_text() == "pcb export gerbers\n"
