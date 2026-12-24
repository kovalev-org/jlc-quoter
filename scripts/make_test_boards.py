"""Regenerate the detection test fixtures in tests/data/ (needs KiCad 10's kicad-cli).

feat4.kicad_pcb: a 4-layer board with every fab feature JLC prices (ENIG, black mask, 2 oz / 1 oz
copper, impedance stackup, bevelled edge connector, castellated holes, vias in a QFN pad, a
press-fit pin, a countersunk hole, untented / filled / backdrilled / blind / micro vias, a 0.09 mm
track, copper over the board edge, the JLC order-number text). Exported as X2 gerbers
(feat4-gerbers.zip) and with every attribute stripped (feat4-bare.zip); plus a plain 2-layer
board (plain2-gerbers.zip).

    uv run python scripts/make_test_boards.py
"""
import re, shutil, subprocess, sys, tempfile, uuid, zipfile
from pathlib import Path

CLI = shutil.which("kicad-cli") or "/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli"
if not Path(CLI).exists():
    sys.exit("kicad-cli not found: install KiCad 10 or put its kicad-cli on PATH")
OUT = Path(__file__).resolve().parents[1] / "tests" / "data"
TMP = Path(tempfile.mkdtemp())
U = lambda: str(uuid.uuid4())


def board(name, *, layers=4, w=80.0, h=50.0, finish="ENIG", mask="Black", silk="White", outer=0.07,
          inner=0.035, thick=1.6, impedance=True, edge_conn="bevelled", castellated=True,
          edge_plating=True, features=True, material="FR4"):
    cu_names = ["F.Cu"] + [f"In{i}.Cu" for i in range(1, layers - 1)] + ["B.Cu"]
    # KiCad 10 layer ids: F.Cu 0, B.Cu 2, In1 4, In2 6, ...
    ids = {"F.Cu": 0, "B.Cu": 2}
    for i in range(1, layers - 1):
        ids[f"In{i}.Cu"] = 2 + 2 * i
    lay = "\n".join(f'\t\t({ids[n]} "{n}" signal)' for n in cu_names)
    lay += '''
		(9 "F.Adhes" user "F.Adhesive")
		(11 "B.Adhes" user "B.Adhesive")
		(13 "F.Paste" user)
		(15 "B.Paste" user)
		(5 "F.SilkS" user "F.Silkscreen")
		(7 "B.SilkS" user "B.Silkscreen")
		(1 "F.Mask" user)
		(3 "B.Mask" user)
		(25 "Edge.Cuts" user)
		(27 "Margin" user)
		(31 "F.CrtYd" user "F.Courtyard")
		(29 "B.CrtYd" user "B.Courtyard")
		(35 "F.Fab" user)
		(33 "B.Fab" user)'''
    diel = (thick - 2 * outer - (layers - 2) * inner - 0.02) / (layers - 1)
    st = [f'(layer "F.SilkS" (type "Top Silk Screen") (color "{silk}"))',
          '(layer "F.Paste" (type "Top Solder Paste"))',
          f'(layer "F.Mask" (type "Top Solder Mask") (color "{mask}") (thickness 0.01))']
    for k, n in enumerate(cu_names):
        t = outer if n in ("F.Cu", "B.Cu") else inner
        st.append(f'(layer "{n}" (type "copper") (thickness {t}))')
        if k < len(cu_names) - 1:
            kind = "core" if k % 2 == 0 else "prepreg"
            st.append(f'(layer "dielectric {k + 1}" (type "{kind}") (thickness {diel:.4f}) (material "{material}") (epsilon_r 4.5) (loss_tangent 0.02))')
    st += [f'(layer "B.Mask" (type "Bottom Solder Mask") (color "{mask}") (thickness 0.01))',
           '(layer "B.Paste" (type "Bottom Solder Paste"))',
           f'(layer "B.SilkS" (type "Bottom Silk Screen") (color "{silk}"))',
           f'(copper_finish "{finish}")', f'(dielectric_constraints {"yes" if impedance else "no"})']
    if edge_conn:
        st.append(f"(edge_connector {edge_conn})")
    if castellated:
        st.append("(castellated_pads yes)")
    if edge_plating:
        st.append("(edge_plating yes)")
    stack = "\n\t\t\t".join(st)

    items = []
    # outline
    for (x0, y0, x1, y1) in ((0, 0, w, 0), (w, 0, w, h), (w, h, 0, h), (0, h, 0, 0)):
        items.append(f'(gr_line (start {x0} {y0}) (end {x1} {y1}) (stroke (width 0.05) (type default)) (layer "Edge.Cuts") (uuid "{U()}"))')
    fps = []
    if features:
        # gold fingers: 8 pads on the bottom edge, no paste
        pads = "".join(
            f'\n\t\t(pad "{i + 1}" smd rect (at {i * 2.54 - 8.89} 0) (size 1.5 6) (layers "F.Cu" "F.Mask") (uuid "{U()}"))'
            for i in range(8))
        fps.append(f'(footprint "Test:EdgeConn" (layer "F.Cu") (uuid "{U()}") (at 40 {h - 3})'
                   f'\n\t\t(property "Reference" "EC1" (at 0 -5 0) (layer "F.SilkS") (uuid "{U()}") (effects (font (size 1 1) (thickness 0.15)))){pads})')
        # castellated module edge: 5 plated half holes on the right edge
        pads = "".join(
            f'\n\t\t(pad "{i + 1}" thru_hole circle (at 0 {i * 2.54}) (size 1.6 1.6) (drill 1.0) (property pad_prop_castellated) (layers "*.Cu" "*.Mask") (uuid "{U()}"))'
            for i in range(5))
        fps.append(f'(footprint "Test:Castellated" (layer "F.Cu") (uuid "{U()}") (at {w} 10)'
                   f'\n\t\t(property "Reference" "M1" (at -3 0 0) (layer "F.SilkS") (uuid "{U()}") (effects (font (size 1 1) (thickness 0.15)))){pads})')
        # QFN with vias in the exposed pad (via-in-pad)
        pads = "".join(
            f'\n\t\t(pad "{i + 1}" smd roundrect (at {-1.95 if i < 8 else 1.95} {(i % 8) * 0.5 - 1.75}) (size 0.8 0.25) (layers "F.Cu" "F.Paste" "F.Mask") (roundrect_rratio 0.25) (uuid "{U()}"))'
            for i in range(16))
        pads += f'\n\t\t(pad "17" smd rect (at 0 0) (size 2.6 2.6) (layers "F.Cu" "F.Paste" "F.Mask") (uuid "{U()}"))'
        fps.append(f'(footprint "Test:QFN16" (layer "F.Cu") (uuid "{U()}") (at 25 20)'
                   f'\n\t\t(property "Reference" "U1" (at 0 -3 0) (layer "F.SilkS") (uuid "{U()}") (effects (font (size 1 1) (thickness 0.15)))){pads})')
        # rotated 0603 on the bottom, to check pad transforms
        fps.append(f'(footprint "Test:R0603" (layer "B.Cu") (uuid "{U()}") (at 50 20 90)'
                   f'\n\t\t(property "Reference" "R1" (at 0 -2 90) (layer "B.SilkS") (uuid "{U()}") (effects (font (size 1 1) (thickness 0.15)) (justify mirror)))'
                   f'\n\t\t(pad "1" smd roundrect (at -0.8 0 90) (size 0.9 0.95) (layers "B.Cu" "B.Paste" "B.Mask") (roundrect_rratio 0.25) (uuid "{U()}"))'
                   f'\n\t\t(pad "2" smd roundrect (at 0.8 0 90) (size 0.9 0.95) (layers "B.Cu" "B.Paste" "B.Mask") (roundrect_rratio 0.25) (uuid "{U()}")))')
        # press-fit pin and a countersunk mounting hole
        fps.append(f'(footprint "Test:PressFit" (layer "F.Cu") (uuid "{U()}") (at 60 15)'
                   f'\n\t\t(property "Reference" "J2" (at 0 -3 0) (layer "F.SilkS") (uuid "{U()}") (effects (font (size 1 1) (thickness 0.15))))'
                   f'\n\t\t(pad "1" thru_hole circle (at 0 0) (size 1.8 1.8) (drill 1.02) (property pad_prop_pressfit) (layers "*.Cu" "*.Mask") (uuid "{U()}")))')
        fps.append(f'(footprint "Test:Countersink" (layer "F.Cu") (uuid "{U()}") (at 8 8)'
                   f'\n\t\t(property "Reference" "H1" (at 0 -3 0) (layer "F.SilkS") (uuid "{U()}") (effects (font (size 1 1) (thickness 0.15))))'
                   f'\n\t\t(pad "" np_thru_hole circle (at 0 0) (size 3.2 3.2) (drill 3.2) (front_post_machining countersink (size 6) (angle 90)) (layers "*.Cu" "*.Mask") (uuid "{U()}")))')
        vias = [
            (25, 20, 0.45, 0.2, ""), (25.8, 20.8, 0.45, 0.2, ""), (24.2, 19.2, 0.45, 0.2, ""),   # in the EP
            (35, 10, 0.6, 0.3, '(tenting (front no) (back no))'),                                  # untented
            (37, 10, 0.6, 0.3, '(capping yes) (covering (front yes) (back yes)) (plugging (front yes) (back yes)) (filling yes)'),
            (39, 10, 0.6, 0.3, '(tertiary_drill (size 0.5) (layers "B.Cu" "In1.Cu"))'),            # backdrilled
            (41, 10, 0.5, 0.25, ""),
        ]
        for x, y, s, d, extra in vias:
            items.append(f'(via (at {x} {y}) (size {s}) (drill {d}) (layers "F.Cu" "B.Cu") {extra} (net 0) (uuid "{U()}"))')
        if layers >= 4:
            items.append(f'(via blind (at 43 10) (size 0.45) (drill 0.2) (layers "F.Cu" "In1.Cu") (net 0) (uuid "{U()}"))')
            items.append(f'(via micro (at 45 10) (size 0.3) (drill 0.1) (layers "F.Cu" "In1.Cu") (net 0) (uuid "{U()}"))')
        # thin track
        items.append(f'(segment (start 30 30) (end 45 30) (width 0.09) (layer "F.Cu") (net 0) (uuid "{U()}"))')
        items.append(f'(segment (start 30 31) (end 45 31) (width 0.2) (layer "B.Cu") (net 0) (uuid "{U()}"))')
        # edge plating: copper on the left edge
        items.append(f'(gr_rect (start -0.2 15) (end 1.5 35) (stroke (width 0) (type solid)) (fill yes) (layer "F.Cu") (uuid "{U()}"))')
        items.append(f'(gr_rect (start -0.2 15) (end 1.5 35) (stroke (width 0) (type solid)) (fill yes) (layer "B.Cu") (uuid "{U()}"))')
        # order-number placeholder
        items.append(f'(gr_text "JLCJLCJLCJLC" (at 60 40 0) (layer "F.SilkS") (uuid "{U()}") (effects (font (size 1 1) (thickness 0.15))))')

    text = f'''(kicad_pcb
	(version 20250926)
	(generator "pcbnew")
	(generator_version "10.0")
	(general
		(thickness {thick})
		(legacy_teardrops no)
	)
	(paper "A4")
	(layers
{lay}
	)
	(setup
		(stackup
			{stack}
		)
		(pad_to_mask_clearance 0)
		(tenting (front yes) (back yes))
		(pcbplotparams
			(layerselection 0x00000000_00000000_55555555_5755f5ff)
			(usegerberextensions yes)
			(usegerberattributes yes)
			(usegerberadvancedattributes yes)
			(creategerberjobfile yes)
		)
	)
	(net 0 "")
	{chr(10).join(fps)}
	{chr(10).join(items)}
)
'''
    p = (OUT if name == "feat4" else TMP) / f"{name}.kicad_pcb"
    p.write_text(text)
    return p


def export(pcb: Path, x2=True):
    d = TMP / (pcb.stem + ("-gerbers" if x2 else "-plain"))
    d.mkdir(exist_ok=True)
    args = [CLI, "pcb", "export", "gerbers", "-o", str(d) + "/", "-l",
            ",".join(["F.Cu", "B.Cu", "In1.Cu", "In2.Cu", "F.Mask", "B.Mask", "F.Paste", "B.Paste",
                      "F.SilkS", "B.SilkS", "Edge.Cuts"])]
    if not x2:
        args += ["--no-x2", "--no-netlist"]
    subprocess.run(args + [str(pcb)], check=True, capture_output=True)
    subprocess.run([CLI, "pcb", "export", "drill", "-o", str(d) + "/", "--excellon-separate-th",
                    "--generate-map", "--map-format", "gerberx2", str(pcb)], check=True, capture_output=True)
    return d


def pack(d: Path, name: str, strip: bool = False) -> Path:
    """Zip a gerber folder (no drill maps); strip=True removes every X2 attribute and the job file."""
    z = OUT / f"{name}.zip"
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in sorted(d.iterdir()):
            if "drl_map" in f.name or (strip and f.suffix == ".gbrjob"):
                continue
            text = f.read_text()
            if strip:
                text = "\n".join(l for l in text.splitlines()
                                 if not re.match(r"%T[OADF]|G04 #@!|; *#@!", l)) + "\n"
            zf.writestr(f.name, text)
    return z


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    p = board("feat4")
    g = export(p)
    print(pack(g, "feat4-gerbers"), pack(g, "feat4-bare", strip=True))
    p = board("plain2", layers=2, finish="HAL lead-free", mask="Green", silk="White", outer=0.035, impedance=False,
              edge_conn=None, castellated=False, edge_plating=False, features=False, thick=1.0)
    print(pack(export(p), "plain2-gerbers"))
    (OUT / "feat4.kicad_prl").unlink(missing_ok=True)
    shutil.rmtree(TMP)
