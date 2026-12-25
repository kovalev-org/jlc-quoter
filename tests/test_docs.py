"""The documentation: its links lead somewhere, and every `jlcq` command in it runs."""
import re
import shlex
import shutil
from pathlib import Path

import pytest

from build_pages import PAGES, SITE, documentation
from jlcq import calibrate, cli, parts
from make_test_parts import blocks, box, write_stl

ROOT = Path(__file__).parents[1]
DATA = ROOT / "tests/data"

TEXTS = [ROOT / name for name in ("README.md", "AGENTS.md", "CONTRIBUTING.md")] + sorted((ROOT / "docs").glob("*.md"))
COMMANDS = sorted({line.split("  #")[0].strip() for text in TEXTS for block in re.findall(r"```sh\n(.*?)```", text.read_text(), re.S)
                   for line in block.splitlines() if line.startswith("jlcq ")}
                  | {c for c in re.findall(r"\| `(jlcq [^`]+)`", (ROOT / "docs/agents.md").read_text())})


@pytest.fixture
def folder(tmp_path, monkeypatch):
    shutil.copy(DATA / "plain2-gerbers.zip", tmp_path / "gerbers.zip")
    shutil.copy(DATA / "feat4.kicad_pcb", tmp_path / "board.kicad_pcb")
    for name in "bracket", "lid":
        write_stl(blocks([box(30, 30, 30)]), tmp_path / f"{name}.stl")
    (tmp_path / "bom.csv").write_text("LCSC Part #,Designator,unit_price,type\nC25804,R1,0.01,basic\n")
    (tmp_path / "positions.csv").write_text("Designator,Layer,Mid X,Mid Y\nR1,Top,2,2\n")
    (tmp_path / "order.toml").write_text(re.search(r"```toml\n(# order.toml.*?)```", (ROOT / "docs/orders.md").read_text(), re.S)[1])
    quotes = re.search(r"```toml\n(\[\[quote\]\].*?)```", (ROOT / "docs/observations.md").read_text(), re.S)[1]
    (tmp_path / "my-quotes.toml").write_text(quotes)
    (tmp_path / "observations").mkdir()
    shutil.copy(tmp_path / "my-quotes.toml", tmp_path / "observations/")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "PartDB", lambda **k: parts.PartDB(tmp_path / "parts.json", **k))
    monkeypatch.setattr(parts, "fetch", lambda code: parts.PartInfo(lcsc=code, type="basic", jlc_price=0.01))
    return tmp_path


@pytest.mark.parametrize("command", COMMANDS)
def test_commands_in_the_documentation(folder, command, capsys):
    if command.startswith("jlcq boards"):
        pytest.skip("writes 27 boards, tested in test_boards")
    try:
        cli.main(shlex.split(command)[1:])
    except SystemExit as e:
        assert e.code in (0, cli.NO_PRICE), e.code
    assert capsys.readouterr().out


def test_recorded_quotes_in_the_documentation(folder, p):
    rows = calibrate.residuals(calibrate.load_observations(["observations"]), p)
    assert len(rows) == 3 and all(modelled == pytest.approx(seen) for _, _, seen, modelled in rows), rows


def test_pages_and_their_links(tmp_path):
    pytest.importorskip("markdown")
    documentation(tmp_path)
    assert {p.stem for p in (ROOT / "docs").glob("*.md")} == set(PAGES)
    ids = {name: set(re.findall(r'id="([^"]+)"', (tmp_path / f"{name}.html").read_text())) for name in PAGES}
    app = {"app/", "app/prints.html"}
    for name in PAGES:
        for link in re.findall(r'href="([^"]+)"', (tmp_path / f"{name}.html").read_text()):
            page, _, part = link.removeprefix(SITE).partition("#")
            if page.startswith("http") or page in app or link == SITE:
                continue
            assert not page or (tmp_path / page).exists(), f"{name}: {link}"
            assert not part or part in ids[page.removesuffix(".html") or name], f"{name}: {link}"
    for text in TEXTS[:3]:
        for link in re.findall(r"\]\(([^)#]+)[^)]*\)", text.read_text()):
            if link.startswith(SITE):
                assert link.removeprefix(SITE) in {"", *app} or (tmp_path / link.removeprefix(SITE)).exists(), link
            elif not link.startswith("http"):
                assert (ROOT / link).exists(), f"{text.name}: {link}"
    assert (tmp_path / "llms-full.txt").read_text().count(f"<!-- {SITE}") == len(PAGES)
