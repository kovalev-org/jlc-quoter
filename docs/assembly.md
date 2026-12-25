# Price an assembled board

Assembly needs a list of parts (BOM) and is better with a placement file (CPL):

```sh
jlcq quote gerbers.zip --bom bom.csv --cpl positions.csv -q 5
jlcq quote gerbers.zip --bom bom.csv --cpl positions.csv -q 5,10,50 --offline
```

The first run looks up the part numbers online. Your design files stay on your computer; only part numbers are sent.
`--offline` uses what was looked up before and the prices in the BOM. When a part has no price, the command shows a partial
total, names the part and [exits with code 3](agents.md#exit-codes). `--json` then has no total.

`-q` is the number of assembled boards. JLCPCB sells bare boards in fixed quantities, so for 7 assembled ones it adds the
price of 10. To assemble fewer than you buy, leave `-q` out: `-s pcb.qty=10 -s pcba.qty=5`.

## The files

**BOM**: JLCPCB's own format (`Comment,Designator,Footprint,LCSC Part #`), an export from KiCad or EasyEDA with a column
of LCSC part numbers, or just `part,qty`. Commas, semicolons and tabs work, and UTF-8, UTF-16 and Windows-1252.
Optional columns, which win over anything looked up: `unit_price` (USD), `type` (basic, preferred, extended), `joints`,
`mount` (smt, tht), `extra`, `moq`, `xray`, `dnp`.

- A `dnp` column with `1`, `yes`, `true`, `x`, `DNP`, `DNF`, `DNI` or "Do not …" leaves the row out. Any other text gives
  a warning and the part is placed.
- The same designator twice, or a quantity that doesn't match the designators, is an error.

**CPL**: placement files of JLCPCB, KiCad and Altium. They tell which side a part is on. A part that is missing there
gives a warning and stays in the price.

## Economic or Standard

JLCPCB assembles in two ways. `jlcq` takes Economic when JLCPCB does, and says why when it takes Standard. Economic is for
up to 50 boards, parts on one side, 1 oz copper, and the thicknesses, colours and finishes in
[JLCPCB's table](https://jlcpcb.com/capabilities/pcb-assembly-capabilities), of which 1.6 mm green is the widest choice.
Half holes, gold fingers, edge plating, 1-layer boards, "Panel by JLCPCB" and some parts need Standard. `-s pcba.tier=standard` sets it yourself.

| | Economic | Standard |
|---|---|---|
| Setup | $8.24 per order | $25.75 per side |
| Stencil | $1.55 | $8.27 per side |
| SMT joints | $0.0017 | $0.0017, $0.0013 above 50,000 joints, $0.0012 above 100,000 |
| Feeder | $3.09 per different extended part | $1.55 per different SMT part of any type |
| Spare parts | for extended parts | for every part |
| Through-hole parts | $3.61, and $0.0165 per joint | the same |
| Packaging | none | $0.50, and $0.30 per m² |
| Fixtures | none | thin boards, and double-sided boards with through-hole parts |
| Nitrogen reflow | always: $0.8279, and $0.01654 per board | off; `pcba.nitrogen = true` |
| X-ray | none | $1.65 per placement of a part that JLCPCB flags |
| "Handing fee" | none | when JLCPCB would also take the order in Economic: up to $15.04 above that price |

Prices of December 2026. `params.toml` holds all of them with their sources.

**Edge rails.** Standard needs rails and fiducials. When your board has none, JLCPCB adds them and charges for the
larger board. Set `pcba.edge_rails = true` to include that, or `false` if your board has rails.

## Joints

JLCPCB charges by soldered pad, and for the pads of the spare parts it buys as well. The best source is the board itself,
`design = "board.kicad_pcb"` or `gerbers = "gerbers.zip"`: `jlcq` counts each part's pads there. For plain Gerbers it matches
the placement file with the pads. Without files it uses LCSC's pin count or the name of the package, and marks a guess with
`!`. You can set the count yourself:

```toml
[pcba.joints]
C356849 = 43       # pads per placement, as JLCPCB counts them
```

## Parts

For every LCSC number `jlcq` asks [LCSC](https://www.lcsc.com) (prices, stock, package),
[jlcsearch](https://jlcsearch.tscircuit.com) (basic, preferred or extended) and JLCPCB's public part page (its own prices,
spares, minimum purchase, X-ray and Standard-only flags, stock). JLCPCB's prices win, because the order is billed with them.

- Answers are kept for 14 days in `.jlcq-cache/parts.json` inside a working copy of this project, otherwise in
  `~/.cache/jlcq/parts.json`. `--refresh` asks again.
- A part without stock stays in the price, with a warning.
- A part that jlcsearch doesn't list is priced and named under the total: JLCPCB may refuse to place it even when its page
  shows stock. Check it on the order form.

`jlcq bom bom.csv -n 10` shows joints, part types and the cost of the parts without pricing a board.
`jlcq parts C25804 C2040` shows what is known about single parts.

## More options

Keys of the `[pcba]` section, or `-s pcba.KEY=VALUE`: `tier`, `qty` (boards to assemble), `sides`, `nitrogen`,
`edge_rails`, `depanel`, `baking`, `confirm_placement`, `flex`, `pre_reflow_joints`. Without a BOM, give the counts
yourself: `smt_joints`, `tht_joints` (per board), `unique_basic`, `unique_extended`, `unique_preferred`, `parts_cost`
(whole order), `xray_components`.

`depanel` and `baking` are charged after JLCPCB's review. The form shows them but leaves them out of its total; `jlcq`
includes them.
