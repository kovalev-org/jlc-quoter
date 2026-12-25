# Price a circuit board

The shortest way is the [browser app](app/): drop a Gerber ZIP or a `.kicad_pcb` file. Everything below is for the
command line, which knows every option of JLCPCB's order form for FR-4 boards with 1, 2, 4 or 6 layers.

## From production files

```sh
jlcq quote gerbers.zip                       # five boards
jlcq quote board.kicad_pcb -q 5,10,50        # price breaks
jlcq quote gerbers.zip -s pcb.finish=enig    # change what the files say, or don't say
```

A ZIP or folder needs the copper, outline, mask, paste and drill files. `jlcq` reads the layers, size, thinnest track,
smallest via, half holes, panel and more from them, and lists what it assumed because the files don't say it.
`jlcq detect board.kicad_pcb` shows every option it found and where each one comes from.

If the files name something that JLCPCB doesn't sell, such as immersion silver, a 2.4 mm board or 1.5 oz copper, there is
no price until you choose what it does sell: `-s pcb.finish=enig`. An unknown colour is only replaced by the default, with a note.

## From numbers

```sh
jlcq pcb -s layers=2 -s size=100x100 -q 5
jlcq pcb -s size=150x100 -s finish=enig -q 5,30,100,500
```

`jlcq pcb` takes the option alone (`-s finish=enig`). `jlcq quote`, which can hold more than a board, takes it with its
section (`-s pcb.finish=enig`).

```text
== PCB 2L 100x100mm x5
  Board (promo)                            2.00  [board]  (2L promo)
  TOTAL                                    2.00   $0.4000/board
```

## Options

These are the keys for `-s KEY=VALUE` and for the `[pcb]` section of an [order file](orders.md). The first value is the
default, the one JLCPCB's form starts with.

| Key | Values | Notes |
|---|---|---|
| `layers` | 2, 1, 4, 6 | |
| `size` | `100x100` | mm, one board; or `width_mm` and `height_mm` |
| `qty` | 5 | JLCPCB sells fixed quantities: 5, 10, 15, … |
| `thickness` | 1.6, 0.4 to 2.0 | 0.4, 0.6 and 2.0 raise the price and end the promo price |
| `color`, `silk_color` | green, purple, red, yellow, blue, white, black; white, black | |
| `finish` | hasl_leaded, hasl_lead_free, enig, osp | |
| `outer_copper_oz`, `inner_copper_oz` | 1, 2, 2.5, 3.5, 4.5; 0.5, 1, 2 | 2.5 and more on 2 layers only |
| `via_covering` | tented, untented, plugged, epoxy_filled, copper_paste_filled | plugged is free on 4 layers, epoxy on 6 |
| `min_via` | 0.3, 0.25, 0.2, 0.15, 0.1 | the hole in mm; follows from `min_hole_mm` when you leave it out |
| `min_trace_mm` | 0.127 | |
| `material`, `brand` | tg135, tg140, tg150, tg155, tg170; any, kb, shengyi, nanya | |
| `via_plating` | default, conductive_adhesive, horizontal | |
| `impedance`, `impedance_tolerance`, `impedance_report` | false; 20, 10 (%); false | ±10% and the report: 4 layers and more |
| `appearance`, `silkscreen_tech` | standard, superb; standard, high_precision, multicolor, high_definition | |
| `outline_tolerance` | 0.2, 0.1 | mm |
| `countersink` | none, 90, 135 | degrees |
| `castellated`, `edge_plating`, `blind_slots`, `press_fit`, `backdrill`, `kelvin_test` | false | press-fit and backdrill: 4 layers and more |
| `gold_fingers`, `gold_fingers_bevel` | false | |
| `inspection_report` | none, final, electrical, reliability, microsection, rohs, ionic, nickel_corrosion, sem | a name or a list |
| `flying_probe` | what JLCPCB does by itself | true for the full test on small orders |
| `confirm_production_file`, `remove_order_number`, `ul_marking`, `barcode_2d` | false | |
| `package_box`, `paper_between`, `humidity_card`, `no_xout` | jlc, blank; false | |
| `product_type` | industrial, aerospace, medical | |
| `panel`, `panel_x`, `panel_y`, `panel_spacing_mm`, `rails`, `rail_mm`, `designs` | none | see below |

An option that JLCPCB doesn't offer for your number of layers has no price: `jlcq` says why and gives no total.

## Panels

- **"Panel by JLCPCB"**, `panel = "jlc"`: `size` is one board, `panel_x` and `panel_y` count the boards along its width
  and height, `rails` is `x`, `y` or `both`. JLCPCB cuts the boards with V-cuts and no gap; set `panel_spacing_mm` if
  you need one. `qty` counts panels, and so does `-q` unless the boards get assembled.
- **"Panel by Customer"**, `panel = "customer"`: your files already hold the panel, and `size` is the whole panel.
- **Different boards on one panel**: set `designs`. Each design after the first adds $4.06 to the board and a second
  setup fee to the assembly. `jlcq` counts designs by comparing the sizes of the boards, so set the number yourself when
  different boards have one size, or when nothing joins the boards:
  [JLCPCB counts each loose board as a design](https://jlcpcb.com/help/article/different-design-in-your-pcb-files).

## What is read from the files

The sources, the most trusted first:

1. **KiCad board** (`.kicad_pcb`, KiCad 6 to 10): the stackup with thickness, colours, finish, copper weights and
   materials; every via with its drill, tenting, plugging, filling and backdrill; every pad, for half holes, press-fit
   and countersinks; the thinnest track; the outline, also of panels; and JLCPCB's order number placeholder.
2. **KiCad's Gerber job file** (`.gbrjob`, inside the ZIP): thickness, finish, impedance, half holes, press-fit, edge
   plating, edge connector, materials and copper weights.
3. **Gerber and drill files**: layers, outline, boards on a panel, track widths, holes and vias, tenting, vias in pads,
   half holes, gold fingers, copper past the edge, blind, buried and backdrill files. X2 attributes help but aren't
   needed. Drill files can be Excellon or Gerber X2.

If several files hold an outline, `jlcq` follows [JLCPCB's rule](https://jlcpcb.com/help/article/instructions-for-ordering):
the lowest `.GM` number with a complete outline, `.GKO` last. An X2 profile file wins over all of them. It names the
files it ignored if their size differs.

What files can't say (outline tolerance, brand, packaging, reports, build time) stays at JLCPCB's default and is listed.
Vias in pads are reported, not charged: the form doesn't ask for filled vias there.

## What isn't included

- **Shipping, duties, taxes and coupons.**
- **Charges after a person at JLCPCB has looked at the files.** Its help page lists
  [when that happens](https://jlcpcb.com/help/article/in-what-cases-will-there-be-charged-extra), for example keyboard
  boards and boards with many slots or large cut-outs. The form doesn't show these charges either.
- **Boards the form quotes elsewhere:** HDI (blind or buried vias), flex, aluminium and other base materials. `jlcq`
  says so when it finds one, and gives no total.
- **Build time.**

[How exact the numbers are](accuracy.md) has the measured errors. To add parts and their placement, go on with
[assembly](assembly.md).
