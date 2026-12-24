<img src="assets/icon.svg" width="64" height="64" alt="">

# jlc-quoter

Offline JLCPCB PCB + PCBA cost estimator. All prices are in USD and exclude shipping and tax.
The model's rates live in [`params.toml`](params.toml). They can be fitted to real quotes you
copy from JLC's quote form.

```sh
uv run jlcq pcb -s layers=2 -s size=100x100 -q 5          # one quote with a full breakdown
uv run jlcq pcb -s size=150x100 -s finish=enig -q 5,30,100,500   # price-break table
uv run jlcq quote examples/job.toml                        # PCB + assembly from a BOM
uv run jlcq quote examples/job.toml -q 5,10,30 -s pcba.tier=standard
uv run jlcq bom examples/bom.csv -n 10                     # joints, unique parts, parts cost
uv run jlcq parts C25804 C2040                             # LCSC prices + JLC basic/extended
uv run jlcq detect board.kicad_pcb -q 10                   # read the PCB options off the design, then quote
uv run jlcq detect gerbers.zip                             # ... or off the gerbers
```

## Trace design reports

Run `uv run jlcq web` and open [Trace](http://127.0.0.1:8765).
Use **Read design** to select a Gerber ZIP or KiCad board, optional BOM and
placement CSVs. Uploads start at five boards. Change the batch size later in
**Quantities**. Trace reads component counts from the BOM. **Cost breakdown**
itemizes fabrication, assembly setup and other fees. **Components** shows
purchased quantities, extras, unit prices and line totals. Hover or focus a
dotted label for help. Use **Design options** to combine changes or reset.
**Board view** shows front and back outlines, traces, pads and drills when
available. Linked parts highlight their pads when the design identifies them.
The preview omits copper pours, component bodies and silkscreen.
Open **Change** beside a selected setting. Each alternative shows the new order
total and how much it adds or saves. Choose **Select** to apply it. Some alternatives require a board redesign.
An assumed value means the files did not determine the choice.

### Share a browser quote

On [Trace](https://raemond.com/jlc-quoter/), select **Share** to copy a link
or download a self-contained HTML file. An agent can call
`await window.jlcq.share()` and give the recipient the returned `url`.
Use `await window.jlcq.share({download:true})` and attach the file if the URL
is too long for chat or comes back null. No hosting account is required.
The compressed quote is in the URL fragment or file. Treat both as private.
Anyone with a copy can see the geometry, components, assumptions and prices.
The saved selection becomes the starting point for one change at a time.

### Agent handoff

For a report that works without the server, run

```sh
uv run jlcq report gerbers.zip --bom bom.csv --cpl positions.csv -q 10 -o board.quote.html
```

The command prints JSON and writes a standalone HTML file with no production
files embedded. Treat the report as sensitive. It includes board geometry,
part identifiers, prices and warnings. Standalone reports support one change
at a time. Reset to compare another choice.
Use `report_path` to show the report. Review `status`, `missing_prices`, `not_in_library`,
`sources`, `warnings` and `switches` before summarizing it. The CLI reads
cached prices by default. Add `--lookup` to query external catalogs with part
numbers. Missing prices yield a partial subtotal.

An agent on the same machine can also submit files to the running local app
and give the user the resulting `review_url`. The link works until the server
stops. The server discards uploaded files after computing the report and keeps
the results in memory. The following example uses Python's standard library.

```python
from base64 import b64encode
from pathlib import Path
import json
from urllib.request import Request, urlopen

paths = {"gerbers": "board.zip", "bom": "bom.csv", "cpl": "positions.csv"}
files = {key: b64encode(Path(path).read_bytes()).decode() for key, path in paths.items()}
body = json.dumps({"name": "Controller", "qty": 10, "files": files}).encode()
request = Request("http://127.0.0.1:8765/agent", body, {"Content-Type": "application/json"})
with urlopen(request) as response:
    result = json.load(response)
print(result["status"], result["review_url"])
```

Use `design` for a KiCad file. Omit `bom` and `cpl` for a bare board.
The local API is available only to clients on this computer. The static site
performs its own analysis in the browser.

### Static build for GitHub Pages

The static build runs the same Python engine in a WebAssembly worker. It does
not need an application server. All runtime files are bundled with the site.
Imported files stay in the browser's memory. Reload the page to clear them.
The upload form can look up LCSC numbers online. Turn lookup off to keep
part numbers local. A BOM price always wins. Missing prices give a partial
subtotal. JavaScript queries JLCSearch directly for catalog prices, part
classifications and assembly restrictions. The browser runs all quote
calculations locally. For detailed price breaks, inventory and X-ray flags,
pass a local PartInfo catalog through the agent interface.
Only confirmed JLC stock counts drive shortage estimates. A missing stock
count stays unknown. No private CLI cache is bundled.

The cost breakdown automatically compares full assembly, assembly excluding
short or unpriced BOM lines, and bare fabrication. Missing prices leave the
full estimate partial. Unknown inventory stays in the reduced estimate and
is flagged. Check the hand-solder list for quantities and references.

You can drop a local `parts.json` from the CLI cache alongside the boards.
Empty fields in a cached record do not replace online data.
Only matching BOM entries are included in the report. Inventory with a
timestamp expires after 72 hours. Browser estimates include dated JLC data
for C18212911 and C356849, including Standard-only and X-ray flags. These
records are snapshots. Verify availability before ordering.

See [the agent interface](src/jlcq/web/llms.txt) for single and batch quotes,
the JSON report, and how to pass a local catalog. The browser caches successful
lookups in memory for 15 minutes.

Build into a fresh directory and publish only that directory as the site root.
The archive includes the pricing engine and rates. The build excludes local
parts, quote history, project files and credentials.

```sh
runtime=$(mktemp -d)
npm install --prefix "$runtime" --ignore-scripts pyodide@0.27.7
uv run python scripts/build_pages.py "$runtime/site" "$runtime/node_modules/pyodide"
```

## Quote from production files

```sh
uv run jlcq quote gerbers.zip --bom bom.csv --cpl positions.csv -q 5
uv run jlcq quote gerbers.zip --bom bom.csv --cpl positions.csv --offline -q 5,10,50
```

Use a ZIP or folder containing the copper, outline, mask, paste and drill files.
A KiCad board also works in place of the ZIP. No TOML is required. The first run
can query part numbers for prices and assembly data. Design files stay local.
`--offline` uses cached parts and explicit BOM prices. Missing prices produce a
partial total and suppress incomplete price-break rows. Warnings for all
quantities are printed once below the table.

Use a BOM of the parts you want assembled. Repeated part codes share price breaks,
purchase minimums and spares. A `DNP` column with `1`, `yes`, `y`, `true`,
`x`, `DNP`, `DNF`, `DNI` or `Do not ...` excludes the whole row. Any other text gives a
warning and the part is placed. Duplicate BOM designators and inconsistent quantities are
errors, and so is a BOM designator that the CPL has twice. A missing CPL entry or stock shortage produces a warning and the part
remains in the estimate. Apply substitutions to the BOM before comparing orders.

- The default quantity is five. If the files omit the finish, assembly quotes
  assume lead-free HASL, or the finish that Economic takes the board with (HASL
  with lead for red and white, ENIG for 6 layers). Set e.g. `-s pcb.finish=enig`
  to change it.
- With a BOM, automatic tier selection starts with Economic and switches to
  Standard where JLC doesn't take the order in Economic: the board (see
  "Economic or Standard" below), more than 50 boards, parts on both sides or
  a Standard-only part. Use `-s pcba.tier=standard` to match an explicit
  selection. If JLC has to add edge rails, include `-s pcba.edge_rails=true`.
- For a detected customer panel the BOM and CPL are assumed to cover the
  full panel. Quantity counts panels. Set the actual array dimensions
  (e.g. `-s pcb.panel_x=2 -s pcb.panel_y=1`) for a per-board BOM instead.
  References that the panel's gerbers repeat on every board are then counted once.
- The quote prices the detected via tier. On OpenFlops the 0.2 mm drills add
  $17.91 to the five-board order. The saved $73.20 order used the default
  pricing reproduced by `-s pcb.min_via=0.3`. Verify the manufacturing
  requirements before overriding a detected tier.

## How accurate is it?

Checked against real JLC quotes captured on 2026-12-08..11 and 2026-12-24 (`observations/`). The rates
were read off these same quotes, so the table shows that the model has the right structure, not how it
does on orders nobody has measured:

| | quotes | match to the cent | the others |
|---|---|---|---|
| Bare PCB totals (quote page and its price API) | 277 | 277 | |
| Every PCB form option, 1/2/4/6 layers (price API) | 1,279 | 1,279 | |
| Assembly totals (Economic + Standard) | 240 | 233 | 1-2¢, and $22.17 on one (below) |
| Assembly line items (fees, excluding the board) | 1,757 | 1,748 | 1-2¢, and the handling fee of that order |
| The board's price inside those assembly orders | 121 | 121 | |

JLC changes its prices. A quote is compared with the rates of its day: `[[superseded]]` rows at the end of
`params.toml` keep the ones that have changed since, such as the 5-board promo ($4 until December 2026, now $2).

**Bare PCB (FR-4, 1/2/4/6 layers).** The model reproduces JLC's structure:

- Promo prices: qty 5 and 10, boards up to 102x102. 1L/2L $2 and $5; 4L $2 and $8 up to about 52x52
  and 51x51, $8 and $14 above; 6L $32 and $47. Orders of 2–4 boards (assembly only) pay the 5-piece
  price. Panelized orders never get it.
- A small-batch and a production regime picked by qty. 1L/2L switch at 40, 4L at 75 (6L assumed 75).
  Each regime has its own engineering fee and $/m² rate; the board line is rounded up to $0.10.
- Film on production orders; e-test on production 4L/6L orders ("Flying Probe Fully Test" is
  forced there), and on 1L/2L orders when the full test is on (castellated boards, and every board
  going to assembly). Otherwise 2L production orders get the free random test and 1L none.
- The large-board fee above 0.065 m² per board or panel, the fee for a side of 600 mm or more ($30.08,
  plus $15.04 per m² on production orders), and edge rounding under 30 mm.
- The auto "confirm production file" fee once a bare-PCB order passes $300.
- Every option on the quote form, measured on 17 sizes/quantities across 1/2/4/6 layers
  (`observations/pcb-options-2026-12-11.toml`). Most are `fixed + per m²` of the order, in
  multiples of $1.654. Each is a `PcbSpec` field (job `[pcb]` key):

  | Field | Values (default first) | Notes |
  |---|---|---|
  | `thickness` | 1.6, 0.4 .. 2.0 | 0.4/0.6/2.0 raise the engineering fee and/or board rate, break the promo |
  | `color`, `silk_color` | green, purple, red, yellow, blue, white, black; white/black | 1L: white/black +$16.60, others +$33.10; 2L: free (red/yellow +$16.60 on production orders); 4L: +$5..8 (red/yellow +$16.60 on production orders); 6L: +$33.10 |
  | `finish` | hasl_leaded, hasl_lead_free, enig, osp | |
  | `outer_copper_oz`, `inner_copper_oz` | 1, 2, 2.5, 3.5, 4.5; 0.5, 1, 2 | 2.5+ oz on 2L only |
  | `via_covering` | tented, untented, plugged, epoxy_filled, copper_paste_filled | plugged is free on 4L, epoxy free on 6L; filled vias add the via-plating line like the form does |
  | `min_via` | 0.3, 0.25, 0.2, 0.15, 0.1 (hole mm) | defaults to the tier `min_hole_mm` needs; detection counts vias and small plated holes in footprints (thermal vias) |
  | `material`, `brand` | tg135, tg140, tg150, tg155, tg170; any, kb, shengyi, nanya | |
  | `via_plating` | default, conductive_adhesive, horizontal | |
  | `impedance`, `impedance_tolerance`, `impedance_report` | false; 20, 10 (%) | ±10% and the report: 4L+ |
  | `appearance`, `silkscreen_tech` | standard, superb; standard, high_precision, multicolor, high_definition | |
  | `outline_tolerance` | 0.2, 0.1 (mm) | |
  | `countersink` | none, 90, 135 (degrees) | |
  | `blind_slots`, `edge_plating`, `press_fit`, `backdrill`, `kelvin_test` | false | press-fit and backdrill: 4L+ |
  | `inspection_report` | none, final, electrical, reliability, microsection, rohs, ionic, nickel_corrosion, sem | a name or a list |
  | `package_box`, `paper_between`, `humidity_card`, `no_xout` | jlc, blank; false | |
  | free: `castellated`, `gold_fingers`, `gold_fingers_bevel`, `remove_order_number`, `ul_marking`, `barcode_2d`, `product_type` | | |

  Options JLC doesn't offer on a layer count give a warning and no charge.
- Panels: "Panel by JLCPCB" (`panel = "jlc"`, `panel_x`/`panel_y` boards, V-cut with no gap, 5 mm
  rails on `rails = "x" | "y" | "both"`) is priced as one board of the panel's size, `qty` counting
  panels. Set `panel_spacing_mm` if you need a gap.
  "Panel by Customer" (`panel = "customer"`) prices your panel gerber as drawn.
  Different boards on one panel: set `designs`; each extra design adds $4.06 to the PCB and a
  second setup fee to the assembly ($25.75 Standard). Detection compares board sizes (2.5 mm tolerance
  on tab panels, a turned copy is the same design), so set `designs` yourself when boards of one size
  differ, or when nothing joins the boards:
  [JLC](https://jlcpcb.com/help/article/different-design-in-your-pcb-files) counts each loose board as a
  design. If the BOM covers the whole panel, use
  `panel_x = panel_y = 1` so it is priced once per panel.
- Not modelled: HDI (blind/buried vias), flex, aluminium and other base materials (JLC quotes
  them on other forms; `jlcq` warns), build time. 6L production pricing rests on two sizes.
- Not modelled either: what JLC charges
  [after it has reviewed the files](https://jlcpcb.com/help/article/in-what-cases-will-there-be-charged-extra).
  The page lists keyboard boards ($16.41 + $49.25 per m²) and boards with many slots or
  large cut-outs, so these can cost more than the form says. 4L+ boards with tracks of 0.076 to 0.089 mm give a warning, because JLC adds 20% to those.

**Assembly (PCBA).** Measured through the assembly page's price API at 2–2000 boards, single and
double sided, with panels from 1x2 to 8x8:

| | Economic | Standard |
|---|---|---|
| Setup | $8.24 per order | $25.75 per side |
| Stencil | $1.55 | $8.27 per side |
| SMT joints | $0.0017 at any quantity | $0.0017, $0.0013 above 50,000 joints, $0.0012 above 100,000 |
| Feeder fee | $3.09 per unique extended SMT part (preferred and THT free) | $1.55 per unique SMT part, any type |
| Spare parts | extended parts only: JLC's per-part spares | every part: JLC's per-part spares; basic parts on big orders 0.2% (0402: 0.175% above 10,000 pieces) if that is more |
| Packaging | none | $0.50 + $0.30 per m² of boards (or whole panels, rails included), area rounded up to 0.01 m², price rounded down |
| Fixtures | none | boards of 0.8 mm and thinner, and double-sided boards with THT parts: $8.2705 x 2/3/5/10/15/20 (by quantity of boards or panels) |
| Minimum | none | setup, feeders and SMT joints together at least $0.48 per board or panel ("Single board assembly surcharge") |
| Nitrogen reflow | always on: $0.8279 + $0.01654 per board or panel | off unless `pcba.nitrogen = true`: $99.25 + $0.0331 per board or panel and side |
| "Handing fee" | none | if JLC would also take the order in Economic: what is missing to $15.04 above the Economic price |

**Economic or Standard.** JLC takes an order in Economic with up to 50 boards, parts on one side, 1 oz
copper, and the thickness, colour and finish listed in `pcba.economic.boards` in `params.toml`
(JLC's capability table, checked against the form and the handing fee). Castellated holes, gold
fingers, edge plating, 1-layer boards and "Panel by JLCPCB" need Standard. Unless `pcba.tier` is set, `jlcq`
picks the tier by these rules and says why. If you ask for Economic where JLC refuses it, it prices the order and warns.

Both tiers:
- **Through-hole parts:** $3.61 hand-soldering labor, plus $0.0165 per THT joint, including the spare part's joints (1 spare per THT line).
- **Large boards:** $57.89 when a board or panel exceeds 650 cm². Panels are counted with their rails;
  JLC's prices of 2026-12-08 left the rails out.
- **Spare parts:** JLC buys max(need + `lossNumber`, `leastNumber`) of a part, using its own per-part numbers
  (a JST SH connector +4, a slide switch +8, 1N4148W +14, a single 0603 resistor bought as 20). jlcq
  reads them from JLC's part data (below). The spare parts' joints are billed too.
- **Depaneling** (`pcba.depanel = true`): $1.65 + $0.33 per panel, and $0.033 for each board of a panel
  above ten. **Component baking** (`pcba.baking = true`): $7.94. The form shows both, but leaves them out
  of its total, since JLC charges them after the review. `jlcq` includes them.
- **X-ray:** $1.65 per placement of a part JLC flags for X-ray (modules with pads underneath, BGAs; not
  QFNs), Standard only.
- **Panels:** the quote page only offers Standard assembly for a "Panel by JLCPCB" panel (Economic is
  greyed out); `jlcq` warns. (The price API still prices Economic panels, which is where the economic
  panel observations come from.)
- **Standard-only parts:** some parts (the E73 nRF52840 module, 0201s) can't go on Economic. `jlcq` warns.
- **Edge rails** (`pcba.edge_rails = true`): Standard needs rails and fiducials. When JLC adds them, it
  bills the larger board: a board with a side under 70 mm grows to at least 70 mm there, by 5 mm or more
  at each edge; on a larger board the shorter side grows by 10 mm. Economic needs none. `jlcq` reminds you as long as a job
  doesn't say `true` or `false`.
- **Not measured yet** (kept at help-page `[official]` values): X-ray above 10 parts, pre-reflow (pin-in-paste) joints, flex boards, more than one design on Economic (`setup_per_extra_design`).

A real project: the two boards of a split keyboard (`observations/pcba-skulpt-2026-12-08.toml`) match
to the cent ($44.12 Economic, $151.19 Standard; as 1x2 panels of 10 boards, $90.05 and $224.31;
both halves on one customer panel with 2 designs, 5 panels, $209.52), given JLC's pad counts for three parts LCSC has no
pin count for (`[pcba.joints]`, below).

Four open-source boards from GitHub (`observations/pcba-ext-2026-12-09.toml`: a 4-layer FOC motor
driver with THT on the bottom, a 4-layer RP2040 motor controller, the double-sided Sweep keyboard,
and OpenFlops on Economic) match JLC to the cent on every line but one fee once the BOM holds only the parts
JLC actually placed. What they taught the model:

- A side with only THT parts gets no stencil (one stencil, double setup).
- Double-sided boards pay for fixtures only when they also have THT parts.
- Spares are JLC's `lossNumber` exactly (0 means none, even for basic parts), once per side.
- Pad counts: exposed pads count (`SOP-8-EP` = 9), FFC/FPC connectors add two mounting tabs, and
  numbers inside package names (`TO-220`, `CASE-A-3216`, `SOT-353`) are no longer read as pins.
- 4-layer lead-free HASL uses the production formula even at 5 boards ($5.20, not $1.30).
- On the RP2040 board JLC added a $12.58 "Handing fee" (API `spreadFee`), because the Standard price was
  only $2.46 above what Economic would cost; the two add up to $15.04. This is the one recorded order
  where `jlcq` gets the fee wrong ($34.75): its Economic price comes out $22.17 above JLC's.
- JLC sometimes swaps a BOM part for an equivalent it stocks (two on the RP2040 board).
- Pads counted from the gerbers (`gerbers = ...`, below) match JLC's count on 162 of 164 part
  types across these boards, with no hand-set counts. The two exceptions are JLC's own: an MT60
  connector it counts as 1 pad (3 pins) and a micro-SD socket it counts as 14 (13 pads on the
  board). The two measured billing exceptions live in `[pcba.parts.billed_joints]`
  in `params.toml`. They affect fees only. The physical pad reader is unchanged.

**Components.** Priced from JLC's own price ladder for any BOM row with an LCSC number (see below),
which is what the assembly quote bills; LCSC's ladder is the fallback. Assembly quotes in
`observations/` record JLC's component total as an input, so they test the fees only.

## Reading the PCB options from the design or gerbers

`jlcq detect` works out what to tick on JLC's form, and a job can do it by itself:

```toml
[pcb]
design = "board.kicad_pcb"     # and/or gerbers = "gerbers.zip" (or a folder); a list is fine
qty = 10
finish = "enig"                # keys you set win over what is detected
```

If `[pcb]` names no files, the `[pcba]` `design` / `gerbers` (used for pad counts) are read too
(`detect = false` turns that off). The sources, most trusted first:

1. **KiCad board** (`.kicad_pcb`, KiCad 6..10): the stackup (layers, thickness, mask and silk
   colour, finish, copper weights, materials and TG, impedance, edge connector and bevel,
   castellated pads, edge plating), every via (size and drill → `min_via` tier; tenting,
   covering, plugging, filling, capping → `via_covering`; backdrill; blind/micro → HDI warning),
   every pad (castellated, press-fit, countersink angle, counterbore), the thinnest track, the
   outline (size, several boards → `designs`, a tab-routed panel → `panel = "customer"`, without
   its frame and rails; strips up to 10 mm wide count as boards only when no wider board is on the
   panel and they have paste, plated holes or vias), and
   JLC's `JLCJLCJLCJLC` order-number placeholder.
2. **KiCad gerber job file** (`.gbrjob`, inside the gerber zip): thickness, finish, impedance,
   castellated, press-fit, edge plating, edge connector, materials and copper weights.
3. **The gerbers and drill files**: copper layers, outline size, boards in a panel (step and repeat
   included), track widths,
   holes and vias (X2 attributes when present, else pad rings around small holes), via tenting
   from mask openings, vias inside SMD pads, half holes cut by the board edge (castellated),
   gold fingers (paste-less pads in a row at the edge), copper past the edge (edge plating),
   blind/buried and backdrill drill files. Without X2 attributes this all still works from the
   geometry (tested on attribute-stripped exports). Drill files can be Excellon (separate or merged
   PTH/NPTH, Altium number formats and unplated sections) or Gerber X2. If several files hold an
   outline, jlcq follows [JLC's rule](https://jlcpcb.com/help/article/instructions-for-ordering): the
   lowest `.GM` number with a complete outline, `.GKO` last. Complete means one closed line around
   most of the copper; if no file has that, the largest one is used. An X2 profile file wins over all
   of them. Ignored files of another size are named in a warning.

What files can't say (outline tolerance, brand, packaging, reports, UL mark, build time) stays
at JLC's default and is listed. A finish, thickness or material in the design that has no price here
gives a warning that names what is quoted instead. Vias in pads are reported, not priced: JLC's form doesn't require
filled vias for them, but `jlcq detect` suggests `via_covering = "epoxy_filled"`.

The test boards in `tests/data/` (made by `scripts/make_test_boards.py`, which needs KiCad 10's
`kicad-cli` on PATH or in /Applications) carry every feature.

## Part data (LCSC + JLC)

A BOM can be JLC's own format (`Comment,Designator,Footprint,LCSC Part #`), an export from KiCad or
EasyEDA with an LCSC part column, or a minimal `part,qty` list. Commas, semicolons and tabs work as
separators, and UTF-8, UTF-16 and Windows-1252 as encodings. KiCad's reference ranges (`R1-R4`) are
expanded. For each LCSC number, jlcq looks up:

- [LCSC](https://www.lcsc.com): price ladder (USD), stock, package, pin count, through-hole or SMT
- [jlcsearch](https://jlcsearch.tscircuit.com) (tscircuit's mirror of JLC's parts library):
  basic, preferred or extended
- JLC's public part detail (`cart.jlcpcb.com/shoppingCart/smtGood/getComponentDetail`): JLC's price
  ladder, the spares it adds (`lossNumber`) and its minimum buy (`leastNumber`), its X-ray flag, a
  Standard-only flag, and JLC's stock

These fill the unit price, library type (which drives feeder fees), spares, X-ray, joints per part
and mount type. Any value written in the BOM wins.

**Pad counts.** The best source is the board itself. Give the job the KiCad board file and jlcq
reads each footprint's copper pads, or give it the gerbers and jlcq reads the pad attributes
KiCad 6+ writes on the copper layers (X2 format, on by default). Both agree on every part of the
boards tested (598 parts).

```toml
[pcba]
bom = "bom.csv"
cpl = "positions.csv"
design = "board.kicad_pcb"  # or: gerbers = "gerbers.zip" (zip or folder)
```

On the command line: `jlcq bom bom.csv --design board.kicad_pcb` (or `--gerbers gerbers.zip`).

For plain Gerbers, supply `--cpl positions.csv` with the same origin as the
Gerbers. The matcher checks copper lands against solder mask, paste and plated
drills on the placement side. It recognizes isolated pairs, regular dual rows,
centre pads with split paste and centred test points. Competing patterns or
nearby placements cause it to fall back to part data. Geometry only replaces
uncertain estimates when all placements of a part agree. The BOM output shows
the source of the joint count.

In a replay with all X2 attributes removed, 605 placements matched a supported
pattern across FOC, Sweep, OpenFlops and RP2040. All 605 agreed with the tagged
counts. With the placed BOMs, cached part data, measured billing exceptions and
the same assembly settings, all four assembly subtotals matched the tagged
runs. This checks those boards only. Offset connectors and irregular footprints
can still require part data or an explicit override.

Pads at the same spot count once (a USB-C receptacle's paired pins, a THT pad on every layer),
and close pieces of one pin count once (a thermal pad split into a grid). When no file-based count is available,
the fallback uses LCSC's pin count or the package name
(QFN/DFN get +1 for the exposed pad). When the count is only a guess, the tool prints a `!`
warning. Either way, a `joints` column in the BOM or `[pcba.joints]` in the job file wins:

```toml
[pcba.joints]      # pads per placement, as JLC counts them (mounting pads included)
C356849 = 43       # E73-2G4M08S1C module
C431540 = 7        # MSK12C02 slide switch
```

JLC won't place a part it has no stock of; the quote still counts it and prints a warning.
A part that jlcsearch does not list is still priced, and named under the order total and in the
report: JLC may refuse to place it even if its page shows stock, so check it on the order form.

Results are cached in `.jlcq-cache/parts.json` for 14 days, so repeat quotes work offline. A source
that didn't answer is asked again on the next run, and what is already cached from it is kept.
Use `--offline` to stay off the network (data older than 14 days gives a warning) and `--refresh`
to re-fetch. Requests run one
at a time with a pause between them. `price_source` in `params.toml` `[pcba.parts]` chooses
between JLC's own price ladder (default) and LCSC's. Record JLC's real component total
as `observed.parts` to see which one matches better.

Pass `cpl = "x_cpl.csv"` in a job (or `--cpl` to `jlcq bom`) to detect bottom-side parts. JLC, KiCad
and Altium placement files are read.

## Probe boards

`uv run jlcq boards` writes synthetic boards to upload to JLC's quote page, plus plan
files with each spec already filled in:

- `probe-boards/pcb/pcb-{1,2,4}L-<size>.zip`: blank boards with copper pours, vias and
  mounting holes, in 9 sizes from 10x10 to 400x300 mm. Upload one, then change qty and
  options in the form as `plan-pcb-<N>L.toml` lists.
- `probe-boards/pcba/*.zip` + `_bom.csv` + `_cpl.csv`: assembly boards with 0603 parts
  and a header:

  | board | what it varies |
  |---|---|
  | `pcba-r10`, `pcba-r100`, `pcba-r400` | SMT joint count (20 / 200 / 800 joints, one basic part) |
  | `pcba-5basic` | unique-part count (5 basic parts, 200 joints) |
  | `pcba-tht` | through-hole: 1x10 header C57369 (likely extended) + 10 resistors |
  | `pcba-double` | parts on both sides |

The generator is checked with [gerbonara](https://gitlab.com/gerbolyze/gerbonara):
every file parses and every outline matches its intended size.

## Calibration loop

1. Run `uv run jlcq boards` (see above). Each plan's quotes vary one thing: size,
   quantity, or a single option. `jlcq probe --layers 2` prints the bare-PCB plan
   without generating boards.
2. Enter each spec in JLC's quote form. Copy the numbers into `observed` (the total and any
   breakdown lines), and leave `nan` for quotes you skip.
3. `uv run jlcq check` lists model vs JLC for every recorded number and flags errors over 5%.
4. `uv run jlcq calibrate -f 'pcb.layers.2.regimes.*.rate' -f 'pcb.layers.2.regimes.*.engineering_fee'`
   fits the matched params (Nelder–Mead on log error). Add `--write` to save the results to
   `params.toml`; comments are kept.
5. If no parameter values make the error small, change the model's structure in
   `src/jlcq/model.py` (for example, add a fee JLC charges that the model lacks).

Move a filled-in plan into `observations/`, or point `check` and `calibrate` at it directly.

## Capturing quotes from JLC's site

JLC's quote page is a Vue app. With a logged-in browser tab on `cart.jlcpcb.com/quote`:

- The `Quote` component's setup state holds `form` (the spec) and `countPrice` (JLC's price
  response). The breakdown is in `countPrice.orderCountTolls`, and service fees are in
  `countPrice.serviceFeeVoList`.
- Setting `form.stencilCounts` (the qty) recalculates on its own. Dimensions
  (`form.stencilWidth`, `form.stencilLength`) also need a call to `dimensionsBlur()`. Options are
  easiest to set by clicking the form's buttons; read the echo in
  `countPrice.shoppingItemDetail.customerOrderDetail` to confirm what was priced.
- Watch out for leftover state: 4L forces plugged vias, epoxy vias leave the via-plating service
  selected, and big orders can keep a paid build time selected (`achieveMoney`).
  `scripts/jlc_to_obs.py` strips the last two and converts captured JSON
  (`observations/raw/`) into observation TOML.

Assembly is faster to probe from the assembly page (`cart.jlcpcb.com/smt-order/?pcbFileNo=…`)
once a board, BOM and CPL are uploaded and the "Quote & Order" step has been reached once:

- The page's webpack modules expose its API calls (`window.webpackJsonp`; module 325 has
  `O` = `GET /newShoppingCart/pcbGoods/temp/info` and `L` = `POST /newShoppingCart/calculation`;
  module 1's `I.post` builds new ones).
- The price uses the *saved* temporary PCB record, so to change quantity, size, panel, finish or
  tier, post a modified copy of it to `/newShoppingCart/temp/pcbGoods/add` (the body the quote
  page's NEXT button sends: `{orderServiceAddCartVos, pcbGerberResult, pcbGoods, smtGoodsParam}`),
  then call the calculation with the new `pcbGoodsAccessId` and the stored `smtGoodsCache`.
  This is a temporary record, not the cart.
- Panels: `customerSestencilType = 3`, `sestencilCountX/Y`, `technicsSize = 5` (rail width),
  `needTechnics = 2 | 3 | 4` (rails on all sides / width sides / length sides). JLC's X count runs
  along the length.
- The BOM is fixed by the upload (edits to `selectList` in the request are ignored). Changing the
  assembly side through the API drops the stored BOM; set the side on the quote page instead.
- `scripts/jlc_pcba_to_obs.py` turns the captured rows (`observations/raw/jlc-pcba-*.json`) into
  observations.

## Files

- `params.toml`: every rate. Any numeric leaf is addressable as `a.b.0.c` for fitting.
- `src/jlcq/model.py`: `quote_pcb`, `quote_pcba`
- `src/jlcq/bom.py`: BOM CSV columns are documented at the top of this file
- `src/jlcq/parts.py`: LCSC/JLC lookups and the cache
- `src/jlcq/calibrate.py`: the observation format and the fitter
- `src/jlcq/gerber.py`, `src/jlcq/boards.py`: the probe-board generator
- `src/jlcq/gerbers.py`: Gerber X1/X2 and Excellon reader; `src/jlcq/detect.py`: option detection
- `src/jlcq/pads.py`: pad counts per part (design or gerbers)
- `observations/`: recorded JLC quotes (`*.toml`); raw captures in `observations/raw/`
- `scripts/jlc_to_obs.py`, `scripts/jlc_pcba_to_obs.py`: convert captured quote-page / assembly-page JSON into observations
