"""Option detection from a KiCad design and from gerbers (fixtures: scripts/make_test_boards.py),
and the bare-PCB option prices measured on JLC's quote API (observations/pcb-options-2026-12-11.toml)."""
from pathlib import Path

import pytest

from jlcq import calibrate as C
from jlcq.cli import NO_PRICE, main
from jlcq.detect import detect, pcb_fields
from jlcq.gerbers import load
from jlcq.model import PcbSpec, quote_pcb

DATA = Path(__file__).parent / "data"
ROOT = Path(__file__).parents[1]


def test_gerber_reader():
    layers = load(DATA / "feat4-gerbers.zip")
    cu = sorted((l.index, l.side) for l in layers if l.role == "copper")
    assert [i for i, _ in cu] == [1, 2, 3, 4]
    holes = [h for l in layers for h in l.holes]
    assert any(h.func and "castel" in h.func.lower() for h in holes)
    assert any(not h.plated for h in holes)                      # the NPTH countersink hole


FEAT4 = dict(layers=4, size="80x50", thickness=1.6, castellated=True, gold_fingers=True,
             edge_plating=True, backdrill=True, min_via="0.2", base_material="hdi", via_in_pad=3,
             min_trace_mm=0.09)


def test_detect_design():
    f = pcb_fields(detect([DATA / "feat4.kicad_pcb"]))
    assert f.items() >= {**FEAT4, "finish": "enig", "color": "black", "silk_color": "white",
                         "outer_copper_oz": 2, "inner_copper_oz": 1, "impedance": True,
                         "gold_fingers_bevel": True, "press_fit": True, "countersink": 90,
                         "via_covering": "epoxy_filled"}.items()


def test_detect_gerbers_x2():
    f = pcb_fields(detect([DATA / "feat4-gerbers.zip"]))      # X2 attributes + .gbrjob
    assert f.items() >= {**FEAT4, "finish": "enig", "color": "black", "outer_copper_oz": 2,
                         "inner_copper_oz": 1, "impedance": True, "press_fit": True}.items()


def test_detect_bare_gerbers():
    rep = detect([DATA / "feat4-bare.zip"])                    # geometry only, no attributes
    f = pcb_fields(rep)
    assert f.items() >= FEAT4.items()
    assert {x.key: x.source for x in rep.findings}["finish"] == "default"


def test_detect_plain_board():
    f = pcb_fields(detect([DATA / "plain2-gerbers.zip"]))
    assert f.items() >= dict(layers=2, size="80x50", thickness=1.0, finish="hasl_lead_free",
                             via_covering="tented", min_via="0.3").items()
    for k in ("castellated", "gold_fingers", "edge_plating", "backdrill", "via_in_pad", "press_fit"):
        assert not f.get(k), k


def test_job_fills_pcb_from_design(tmp_path, run):
    job = tmp_path / "job.toml"
    job.write_text(f'[pcb]\ndesign = "{DATA / "feat4.kicad_pcb"}"\nqty = 10\nfinish = "hasl_lead_free"\n')
    out = run("quote", job, code=NO_PRICE)          # it has blind vias
    assert "PARTIAL TOTAL" in out and out.count("another form") == 1
    assert "PCB 4L 80x50mm x10" in out
    assert "Finish hasl_lead_free" in out            # the job's own value wins
    assert "Edge plating" in out and "Backdrill" in out


def test_cli_detect(capsys):
    main(["detect", str(DATA / "plain2-gerbers.zip"), "-q", "5"])
    out = capsys.readouterr().out
    assert "[pcb]" in out and 'finish = "hasl_lead_free"' in out and "TOTAL" in out
    with pytest.raises(SystemExit) as exit:
        main(["detect", str(DATA / "plain2-gerbers.zip"), "-q", "7"])
    assert exit.value.code == NO_PRICE               # JLCPCB sells 5 or 10


def test_option_prices(p):
    q = lambda **k: quote_pcb(PcbSpec(**{"layers": 2, "width_mm": 120, "height_mm": 100, "qty": 100,
                                         "auto_confirm_file": False, **k}), p).total
    base = q()
    assert base == 100.9
    assert round(q(edge_plating=True) - base, 2) == 148.87
    assert round(q(min_via="0.15") - base, 2) == 92.63
    assert round(q(countersink=90) - base, 2) == 122.41
    assert q(press_fit=True) == base                 # not offered on 2 layers (warning)
    assert round(q(layers=4, via_covering="plugged") - q(layers=4), 2) == 0.0
    assert q(layers=6, qty=10, via_covering="epoxy_filled") == 48.5


def test_option_sweep_matches_jlc(p):
    obs = C.load_observations([ROOT / "observations" / "pcb-options-2026-12-11.toml"])
    assert len(obs) > 1200
    worst = 0.0
    for o in obs:
        worst = max(worst, abs(C.predict(o, p).total - o.observed["total"]))
    assert worst <= 0.15
