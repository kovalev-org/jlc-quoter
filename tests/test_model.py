import copy
import tomllib

import pytest

from jlcq import bom, calibrate as C, model as M, params as P, probe
from jlcq.model import PcbaSpec, PcbSpec, quote_pcb, quote_pcba


@pytest.fixture
def p():
    return P.plain(P.load())


def test_promo_2layer(p):
    assert quote_pcb(PcbSpec(layers=2, width_mm=100, height_mm=100, qty=5), p).total == 2.0
    assert quote_pcb(PcbSpec(layers=2, width_mm=102, height_mm=102, qty=10), p).total == 5.0
    old = P.as_of(p, "2026-12-08")                                     # JLC asked $4 then
    assert quote_pcb(PcbSpec(layers=2, width_mm=100, height_mm=100, qty=5), old).total == 4.0
    assert quote_pcb(PcbSpec(layers=2, width_mm=100, height_mm=100, qty=5), P.as_of(p, "2026-12-24")).total == 2.0


def test_promo_rotated_and_broken(p):
    assert quote_pcb(PcbSpec(width_mm=100, height_mm=60, qty=5), p).items()["board"] == 2.0
    q = quote_pcb(PcbSpec(width_mm=103, height_mm=100, qty=5), p)
    assert "engineering" in q.items()
    assert "engineering" in quote_pcb(PcbSpec(qty=15), p).items()      # promo is qty 5/10 only
    q = quote_pcb(PcbSpec(qty=5, thickness=2.0), p)                     # 2.0mm breaks the promo
    assert "opt.thickness" in q.items() and "engineering" in q.items()
    assert quote_pcb(PcbSpec(qty=5, finish="enig"), p).items()["board"] == 2.0   # ENIG keeps it


def test_measured_2layer(p):
    """Spot checks against JLC quotes captured 2026-12-08 (HASL leaded, 1.6mm, green)."""
    cases = {
        ("120x100", 5): 9.8, ("200x150", 5): 18.5, ("100x100", 30): 32.9,
        ("100x100", 100): 85.4, ("50x50", 40): 16.2, ("200x150", 100): 240.0,
        ("400x300", 5): 109.2, ("10x10", 5): 2.2,
    }
    for (size, qty), total in cases.items():
        assert quote_pcb(PcbSpec.from_dict({"size": size, "qty": qty}), p).total == total, (size, qty)


def test_price_per_board_falls_with_qty(p):
    per = [quote_pcb(PcbSpec(width_mm=150, height_mm=100, qty=n), p).total / n for n in (5, 30, 100, 1000)]
    assert per == sorted(per, reverse=True)


def test_economic_fees(p):
    s = PcbaSpec(tier="economic", qty=10, smt_joints=100, unique_basic=3, unique_extended=2)
    it = quote_pcba(s, p).items()
    assert it["setup"] == 8.24 and it["stencil"] == 1.55          # measured 2026-12-08
    assert it["smt"] == pytest.approx(1000 * 0.0017)
    assert it["feeder"] == pytest.approx(2 * 3.09)


def test_double_side(p):
    """Economic: setup once, stencil per side, no fixtures. Standard: both doubled; fixtures only
    when a double-sided board also has THT parts (sweep keyboard: double-sided SMT, no fixture)."""
    it = quote_pcba(PcbaSpec(tier="economic", sides=2, qty=5, smt_joints=10, tht_joints=4), p).items()
    assert it["setup"] == 8.24 and it["stencil"] == 3.09 and "fixtures" not in it
    it = quote_pcba(PcbaSpec(tier="standard", sides=2, qty=100, smt_joints=10, tht_joints=4), p).items()
    assert it["setup"] == 51.5 and it["stencil"] == 16.54
    assert it["fixtures"] == 41.35     # 5 x 8.2705, to the cent
    assert "fixtures" not in quote_pcba(PcbaSpec(tier="standard", sides=2, qty=100, smt_joints=10), p).items()
    assert "fixtures" not in quote_pcba(PcbaSpec(tier="standard", qty=100, smt_joints=10, tht_joints=4), p).items()
    # FOC board: THT-only bottom side -> double setup, one stencil
    it = quote_pcba(PcbaSpec(tier="standard", sides=2, stencil_sides=1, qty=5, smt_joints=10, tht_joints=36), p).items()
    assert it["setup"] == 51.5 and it["stencil"] == 8.27 and it["fixtures"] == 16.54


def test_measured_assembly(p):
    """Whole assembly totals captured 2026-12-08 (50x50 board, mixed BOM, nitrogen on)."""
    mix = dict(smt_joints=265, tht_joints=4, unique_basic=1, unique_extended=1, unique_preferred=1,
               nitrogen=True, board_area_cm2=25.0)
    p = P.as_of(p, "2026-12-08")
    # economic, 10 boards: 8.24 + 1.55 + 12.92 parts + 3.09 + 4.505 + 3.61 + 0.73 + 0.99
    q = quote_pcba(PcbaSpec(tier="economic", qty=10, parts_cost=12.92, extra_tht_joints=4, **mix), p)
    assert q.total == pytest.approx(35.64, abs=0.01)
    # standard, 500 boards: tier 0.0012, attrition joints billed, packing rounded down
    q = quote_pcba(PcbaSpec(tier="standard", qty=500, parts_cost=468.34, extra_smt_joints=200,
                            extra_tht_joints=4, **mix), p)
    assert q.items()["smt"] == pytest.approx(159.24)
    assert q.items()["packing"] == 0.87
    assert q.total == pytest.approx(712.9, abs=0.01)


def test_panel_pcb(p):
    """JLC panel 2x2 of 50x50, 2 mm gaps, 5 mm rails top/bottom -> priced as a 102x112 board."""
    s = PcbSpec(width_mm=50, height_mm=50, qty=5, finish="hasl_lead_free",
                panel="jlc", panel_x=2, panel_y=2, rails="y", panel_spacing_mm=2)
    assert (s.unit_w_mm, s.unit_h_mm) == (102, 112)
    assert PcbSpec(width_mm=50, height_mm=50, panel="jlc", panel_x=2, panel_y=2).unit_w_mm == 100  # V-cut: no gap
    it = quote_pcb(s, p).items()
    assert it["engineering"] == 4 and it["board"] == 5.5 and it["opt.finish"] == 1.4   # no promo
    a = PcbaSpec.from_dict(M.pcba_defaults_from_pcb({"qty": 20, "smt_joints": 200, "nitrogen": True}, s))
    assert a.units == 5 and a.unit_area_cm2 == pytest.approx(102 * 112 / 100)      # rails count
    assert quote_pcba(a, p).items()["nitrogen"] == 0.91          # per panel, not per board


def test_skulpt_panels(p):
    """skulpt keyboard boards, Standard, 1x2 V-cut panels with 5 mm top/bottom rails, 10 boards (JLC: exact)."""
    left = PcbSpec(width_mm=161.66, height_mm=121.58, qty=5, finish="hasl_lead_free",
                   panel="jlc", panel_x=1, panel_y=2, rails="y", flying_probe=True, auto_confirm_file=False)
    assert quote_pcb(left, p).total == 25.70
    a = PcbaSpec.from_dict(M.pcba_defaults_from_pcb(
        {"tier": "standard", "qty": 10, "smt_joints": 106, "extra_smt_joints": 78, "unique_basic": 3,
         "unique_extended": 2, "parts_cost": 20.09}, left))
    it = quote_pcba(a, p).items()
    assert it["packing"] == 0.56            # whole panel incl. rails: 0.50 + 0.30 * 0.21 m^2
    assert round(quote_pcba(a, p).total, 2) == 64.35


def test_skulpt_mixed_panel(p):
    """Left + right halves on one customer panel (2 designs, mouse bites, 5 mm rails), 5 panels,
    Standard (JLC: exact). The BOM covers the whole panel, so it is priced as 1x1."""
    pcb = PcbSpec(width_mm=174.94, height_mm=255.73, qty=5, finish="hasl_lead_free", panel="customer",
                  designs=2, flying_probe=True, auto_confirm_file=False)
    it = quote_pcb(pcb, p).items()
    assert it["designs"] == 4.06 and round(quote_pcb(pcb, p).total, 2) == 31.76
    a = PcbaSpec.from_dict(M.pcba_defaults_from_pcb(
        {"tier": "standard", "qty": 5, "smt_joints": 317, "extra_smt_joints": 456, "unique_basic": 13,
         "unique_extended": 9, "parts_cost": 71.61, "xray_components": 1}, pcb))
    it = quote_pcba(a, p).items()
    assert it["panel"] == 25.75 and it["packing"] == 0.56
    assert round(quote_pcba(a, p).total, 2) == 177.76


def test_large_size_by_array_area(p):
    big = PcbaSpec(qty=5, smt_joints=10, board_area_cm2=25.0, panel_boards=25, array_area_cm2=25.8 * 25.8)
    assert quote_pcba(big, p).items()["large_size"] == 57.89
    ok = PcbaSpec(qty=5, smt_joints=10, board_area_cm2=25.0, panel_boards=24, array_area_cm2=20.6 * 31.0)
    assert "large_size" not in quote_pcba(ok, p).items()


def test_flying_probe_etest(p):
    s = PcbSpec(width_mm=100, height_mm=100, qty=100, finish="hasl_lead_free", flying_probe=True)
    it = quote_pcb(s, p).items()
    assert it["etest"] == 24.9 and it["opt.finish"] == 10.0 and it["total"] == 120.3
    assert "etest" not in quote_pcb(PcbSpec(width_mm=100, height_mm=100, qty=100), p).items()


def test_tht_charges(p):
    it = quote_pcba(PcbaSpec(qty=10, smt_joints=10, tht_joints=20), p).items()
    assert it["hand_labor"] == 3.61
    assert it["manual"] == pytest.approx(200 * 0.0165)
    # spare THT parts' joints are billed too: 1 spare 4-pin header -> 0.07 [measured]
    it = quote_pcba(PcbaSpec(qty=10, smt_joints=10, tht_joints=4, extra_tht_joints=4), p).items()
    assert it["manual"] == 0.73


def test_bom(tmp_path, p):
    f = tmp_path / "b.csv"
    f.write_text("part,qty,type,joints,unit_price\nR,10,basic,2,0.001\nU,1,extended,8,1:0.5;100:0.4\n")
    st = bom.analyze(f, 10, p)
    assert st.smt_joints == 28 and st.unique_basic == 1 and st.unique_extended == 1
    # economic: no SMT attrition at all
    assert st.parts_cost == pytest.approx(100 * 0.001 + 10 * 0.5)
    # standard: basic +max(10, 0.2%) and those extra parts' joints are billed
    st = bom.analyze(f, 10, p, tier="standard")
    assert {l.part: l.buy for l in st.lines} == {"R": 110, "U": 10}
    assert st.extra_smt_joints == 10 * 2


def test_param_glob(p):
    paths = P.match(p, ["pcb.layers.2.regimes.*.rate"])
    assert len(paths) == len(p["pcb"]["layers"]["2"]["regimes"])


def test_probe_plans_parse():
    assert len(tomllib.loads(probe.pcb_plan(2))["quote"]) > 30
    assert tomllib.loads(probe.pcb_plan(4, gerbers=True))["quote"][0]["gerber"].endswith(".zip")


def test_fit_recovers_known_rates(p):
    """Generate quotes from known 'true' rates, start from wrong ones, fit, compare."""
    truth = copy.deepcopy(p)
    for lp in (truth, p):
        lp["pcb"]["round_step"] = 0.0          # smooth loss for the optimiser
    regs = truth["pcb"]["layers"]["2"]["regimes"]
    regs[0].update(engineering_fee=3.0, rate=60.0)
    regs[1].update(engineering_fee=7.0, rate=40.0)
    obs = []
    for size in ("150x100", "200x150", "300x200"):
        for qty in (5, 20, 30, 100, 500, 1000):
            spec = {"size": size, "qty": qty}
            total = quote_pcb(PcbSpec.from_dict(spec), truth).total
            obs.append(C.Obs(f"{size} q{qty}", "pcb", spec, {"total": total}, "synthetic"))
    paths = P.match(p, ["pcb.layers.2.regimes.*.rate", "pcb.layers.2.regimes.*.engineering_fee"])
    fitted, values, before, after = C.fit(obs, p, paths)
    assert after < before * 1e-3
    worst = max(abs(pred - act) / act for _, _, act, pred in C.residuals(obs, fitted))
    assert worst < 0.01


def test_boards_generate(tmp_path, p):
    import csv, zipfile
    from jlcq.boards import generate
    files = generate(tmp_path, [1, 2, 4])
    z4 = zipfile.ZipFile(tmp_path / "pcb" / "pcb-4L-100x100.zip").namelist()
    assert {"board.GTL", "board.G1", "board.G2", "board.GBL", "board.GM1"} <= set(z4)
    assert "board.GBL" not in zipfile.ZipFile(tmp_path / "pcb" / "pcb-1L-50x50.zip").namelist()
    cpl = list(csv.DictReader(open(tmp_path / "pcba" / "pcba-r100_cpl.csv")))
    assert len(cpl) == 100
    # every plan parses and every filled-in quote would run through the model
    for plan in tmp_path.glob("plan-*.toml"):
        for q in tomllib.loads(plan.read_text())["quote"]:
            C.predict(C.Obs(q["name"], q["kind"], q["spec"], {"total": 1.0}, plan.name), p)


def _fake_db(tmp_path):
    import json, time
    from jlcq.parts import PartDB
    now = time.time()
    data = {
        "C1": {"lcsc": "C1", "package": "0603", "type": "basic", "ladder": [[100, 0.002], [1000, 0.001]],
               "jlc_price": 0.0015, "fetched_at": now},
        "C2": {"lcsc": "C2", "package": "LQFN-56(7x7)", "type": "extended", "ladder": [[1, 1.0], [10, 0.9]],
               "jlc_price": 0.95, "fetched_at": now},
        "C3": {"lcsc": "C3", "package": "Through Hole,P=2.54mm", "type": "extended", "pins": 10, "tht": True,
               "ladder": [[10, 0.07]], "fetched_at": now},
    }
    f = tmp_path / "parts.json"
    f.write_text(json.dumps(data))
    return PartDB(path=f, offline=True)


def test_guess_joints():
    from jlcq.parts import guess_joints
    assert guess_joints("0402") == (2, False)
    assert guess_joints("SOT-23-5") == (5, False)
    assert guess_joints("SOT-23") == (3, False)
    assert guess_joints("QFN-32(5x5)") == (33, False)   # + exposed pad
    assert guess_joints("SOIC-8") == (8, False)
    assert guess_joints("SMD")[1] is True


def test_bom_jlc_format_with_lookup(tmp_path, p):
    db = _fake_db(tmp_path)
    bom_f = tmp_path / "bom.csv"
    bom_f.write_text('Comment,Designator,Footprint,LCSC Part #\n'
                     '10k,"R1,R2,R3",0603,C1\nMCU,U1,LQFN56,C2\nHDR,J1,HDR,C3\n')
    cpl_f = tmp_path / "cpl.csv"
    cpl_f.write_text("Designator,Mid X,Mid Y,Layer,Rotation\nR1,1,1,Top,0\nR2,2,2,Bottom,0\nR3,3,3,Top,0\n")
    st = bom.analyze(bom_f, 10, p, db, cpl_f)
    assert st.smt_joints == 3 * 2 + 57 and st.tht_joints == 10
    assert (st.unique_basic, st.unique_extended) == (1, 1)    # THT header not counted for feeders
    assert st.sides == 2
    # C1 (basic, no attrition): 30 pcs at JLC's own price (the default source)
    r = {l.part: l for l in st.lines}
    assert r["C1"].buy == 30 and r["C1"].unit == 0.0015 and r["C1"].price_from == "jlc"
    assert r["C2"].buy == 10 and r["C2"].unit == 0.95
    assert r["C3"].buy == 11 and r["C3"].price_from == "lcsc"  # THT: one spare; no JLC price -> LCSC


def test_bom_jlc_detail_spares(tmp_path, p):
    """JLC's per-part lossNumber/leastNumber, X-ray and Standard-only flags (skulpt keyboard, 5 boards)."""
    import json, time
    from jlcq.parts import PartDB
    det = dict(jlc_detail=True, fetched_at=time.time())
    data = {
        "C160402": {"lcsc": "C160402", "type": "extended", "jlc_ladder": [[1, 0.1263]], "jlc_loss": 4,
                    "jlc_least": 5, "package": "SMD", **det},
        "C25804": {"lcsc": "C25804", "type": "basic", "package": "0603", "jlc_ladder": [[1, 0.0017], [1000, 0.0013]],
                   "jlc_loss": 10, "jlc_least": 20, **det},
        "C356849": {"lcsc": "C356849", "type": "extended", "jlc_ladder": [[1, 7.7823]], "jlc_loss": 0,
                    "jlc_least": 1, "xray": True, "std_only": True, "package": "SMD,18x13mm", **det},
    }
    f = tmp_path / "parts.json"
    f.write_text(json.dumps(data))
    db = PartDB(path=f, offline=True)
    b = tmp_path / "bom.csv"
    b.write_text("part,qty,joints\nC160402,1,4\nC25804,1,2\nC356849,1,43\n")
    eco = bom.analyze(b, 5, p, db, tier="economic")
    r = {l.part: l.buy for l in eco.lines}
    assert r == {"C160402": 9, "C25804": 5, "C356849": 5}      # Economic: spares on extended parts only
    assert eco.extra_smt_joints == 4 * 4 and eco.xray_components == 0
    assert any("Standard-assembly only" in w for w in eco.warnings)
    std = bom.analyze(b, 5, p, db, tier="standard")
    r = {l.part: l.buy for l in std.lines}
    assert r == {"C160402": 9, "C25804": 20, "C356849": 5}     # 5 + 10 spares -> leastNumber 20
    assert std.extra_smt_joints == 4 * 4 + 15 * 2 and std.xray_components == 1


def test_bom_explicit_values_win(tmp_path, p):
    db = _fake_db(tmp_path)
    f = tmp_path / "b.csv"
    f.write_text("part,qty,type,joints,unit_price\nC2,1,basic,4,0.5\n")
    l = bom.analyze(f, 10, p, db).lines[0]
    assert (l.type, l.joints, l.unit, l.price_from) == ("basic", 4, 0.5, "bom")


def test_jlc_price_source(tmp_path, p):
    db = _fake_db(tmp_path)
    q = copy.deepcopy(p)
    q["pcba"]["parts"]["price_source"] = "jlc"
    f = tmp_path / "b.csv"
    f.write_text("part,qty\nC2,1\n")
    assert bom.analyze(f, 10, q, db).lines[0].unit == 0.95


def test_guess_joints_packages():
    """Package names with numbers that are not pin counts (found on open-source boards 2026-12-09)."""
    from jlcq.parts import guess_joints, PartInfo
    assert guess_joints("TO-220")[0] == 3
    assert guess_joints("CASE-A-3216-18(mm)")[0] == 2
    assert guess_joints("SOT-353")[0] == 5 and guess_joints("SOT-666-6")[0] == 6
    assert guess_joints("SMD3528-4P")[0] == 4
    assert guess_joints("SOP-8-EP")[0] == 9           # exposed pad, as JLC counts it
    fpc = PartInfo(lcsc="C5373445", package="SMD,P=0.5mm,Surface Mount,Right Angle",
                   description="CONN FFC FPC 8POS 0.5mm TOP CNT SMD R/A")
    assert fpc.joints()[0] == 10                      # 8 contacts + 2 mounting tabs (JLC componentPad)


def test_count_pads_from_gerbers(tmp_path):
    from jlcq.pads import count_pads
    def pad(ref, pin, x, y):
        return f"%TO.P,{ref},{pin}*%\nX{int(x * 1e6)}Y{int(y * 1e6)}D03*\n%TD*%\n"
    body = "%FSLAX46Y46*%\n%MOMM*%\n%TF.FileFunction,Copper,L1,Top*%\n%ADD10C,0.5*%\nD10*\n"
    body += "".join(pad("R1", p, x, 0) for p, x in (("1", 0), ("2", 1.5)))          # 2 pads
    body += "".join(pad("U1", str(i + 1), i * 0.5, 10) for i in range(8))         # 8 pins
    body += "".join(pad("U1", "9", 1 + dx, 12 + dy) for dx in (0, 1) for dy in (0, 1))  # split EP = 1
    body += pad("J1", "A1", 20, 0) + pad("J1", "B12", 20, 0)                      # shared pad = 1
    body += "".join(pad("J1", "S1", 20 + dx, 5) for dx in (-4, 4))                # 2 shield tabs
    body += "M02*\n"
    (tmp_path / "b-F_Cu.gtl").write_text(body)
    (tmp_path / "b-B_Cu.gbl").write_text(body.replace("Top", "Bot"))              # THT shows twice
    (tmp_path / "b-F_Paste.gtp").write_text(body.replace("Copper,L1,Top", "Paste,Top") + pad("R1", "3", 9, 9))          # paste ignored
    assert count_pads(tmp_path) == {"R1": 2, "U1": 9, "J1": 3}


def test_count_pads_kicad(tmp_path):
    from jlcq.pads import count_pads
    pcb = tmp_path / "b.kicad_pcb"
    pcb.write_text('''(kicad_pcb (version 20240108)
  (footprint "R_0603" (layer "F.Cu") (at 10 10)
    (property "Reference" "R1" (at 0 0))
    (pad "1" smd roundrect (at -0.8 0) (size 0.9 0.9) (layers "F.Cu" "F.Paste" "F.Mask"))
    (pad "2" smd roundrect (at 0.8 0) (size 0.9 0.9) (layers "F.Cu" "F.Paste" "F.Mask")))
  (module "QFN" (layer F.Cu) (at 20 20)
    (fp_text reference U1 (at 0 0) (layer F.SilkS))
    (pad 1 smd rect (at -2 0) (size 0.3 0.8) (layers F.Cu F.Paste F.Mask))
    (pad 2 smd rect (at 2 0) (size 0.3 0.8) (layers F.Cu F.Paste F.Mask))
    (pad 3 smd rect (at 0 0) (size 2 2) (layers F.Cu F.Mask))
    (pad "" smd rect (at -0.5 -0.5) (size 0.8 0.8) (layers F.Paste))
    (pad "" np_thru_hole circle (at 0 3) (size 1 1) (drill 1) (layers *.Cu *.Mask)))
  (footprint "USB" (layer "F.Cu") (at 0 0)
    (property "Reference" "J1" (at 0 0))
    (pad "A1" smd rect (at 1 0) (size 0.3 1) (layers "F.Cu" "F.Paste" "F.Mask"))
    (pad "B12" smd rect (at 1 0) (size 0.3 1) (layers "F.Cu" "F.Paste" "F.Mask"))
    (pad "S1" thru_hole oval (at -4 0) (size 1 2) (drill 0.6) (layers "*.Cu" "*.Mask"))
    (pad "S1" thru_hole oval (at 4 0) (size 1 2) (drill 0.6) (layers "*.Cu" "*.Mask"))))
''')
    assert count_pads(pcb) == {"R1": 2, "U1": 3, "J1": 3}
