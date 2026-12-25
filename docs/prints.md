# Price a 3D printed part

These are the prices of [JLC3DP](https://jlc3dp.com/3d-printing-quote), JLCPCB's 3D printing service: 7 technologies,
38 materials, every colour, finish and threaded insert on its order form, standard and expedited builds.

In a hurry? Drop the model on the [3D print page](app/prints.html). It works in your browser and sends the model nowhere.

## From a model file

```sh
jlcq print bracket.stl                                  # 9600 Resin, the form's first choice
jlcq print bracket.stl --compare                        # every material, cheapest first
jlcq print bracket.stl -s material=pa12-hp -q 1,10,100  # price breaks
jlcq print bracket.stl -s "color=Natural Gray" -s material=pa12-hp -s inserts=4 -s "insert_size=M3*4*5"
jlcq print bracket.stl lid.stl --to US                  # two parts in one order, with delivery to the US
```

```text
== 3D print 9600 Resin White, sanding x1: bracket.stl
  9600 Resin, White                        1.56  [material]  (1 x 1.56, 26.0 g at $0.06/g)
  TOTAL                                    1.56   $1.5600/piece
  Each piece 19.98 cm3, 58.03 cm2 of surface, 40x30x20 mm
  Build time 3 days, without delivery
```

`--compare` shows every material in its first colour, with the finish the form preselects and without inserts. The finish,
colour and inserts you ask for count in the part's own price above the table.

The form takes STL, STEP, OBJ and 3MF, and so does `jlcq`. It measures the volume, the surface and the box around the
part, the three things the price depends on.

- **The box** is the tightest one the form finds, at any angle: a 60 × 30 × 20 mm block stays that size however it stands
  in the file. So turning a part doesn't make it cheaper.
- **Units.** STL and OBJ have none: they are read as millimetres, as JLC3DP does. If a part comes out too small, it was
  probably drawn in inches or metres.
- **Open or broken meshes** get a warning that says what is wrong. The price can then be off, because the volume of an
  open mesh isn't defined. JLC3DP's form shows no such warning.
- **Several separate bodies in one file.** JLC3DP's form calls that an assembly and gives no price until it is split, so
  `jlcq` gives none either. Save each body as a file of its own. In a STEP file every solid counts, even if they touch; in
  a 3MF file bodies with a gap of 0.5 mm, in an STL file with one of 2 mm. Closer ones, and bodies that sit inside each
  other or interlock, can pass, so `jlcq` prices them with a warning. This was found out with 30 files on 2026-12-25; the
  form let all three OBJ files pass.
- **STEP** needs a CAD kernel (OpenCascade, about 65 MB), which `jlcq[step]` in the [install command](index.md#install)
  brings along. The browser page has a small kernel of its own and needs nothing, but it is
  [less exact](accuracy.md#3d-printed-parts).

## Without a file

```sh
jlcq print -s volume_cm3=20 -s size=40x30x20 -s area_cm2=58
```

A CAD program shows the volume and the surface of a part among its properties, and `jlcq` prints them for a file. `size` is the tightest box around it in mm.
Without it, size limits and the fee for large parts aren't checked, and there is no price for delivery or for BJ-316L steel.
`area_cm2` is only needed for finishes that are charged by surface.

## Options

Keys for `-s KEY=VALUE` and for a `[[print]]` section of an [order file](orders.md). In a shell, put quotes around a value
with a space or a `*`: `-s "color=Natural Gray"`.

| Key | Default | Values |
|---|---|---|
| `material` | `9600-resin` | see below; some whole words of the name are enough if only one material has them, like `pa12-hp` |
| `color` | the material's first | `White`, `Black`, … |
| `finish` | what the form preselects | `none`, `sanding`, `spray-painting/matte/black`, …; several as `sanding,spray-painting/matte/black` |
| `inserts` | 0 | brass threaded inserts in each piece |
| `insert_size` | | `M3*5.8*0.56`, `M3*4*5`, `M3*6.25`, `M4*5*4`, `M5*6*5`, `DPLK-M3`, `M4*5*8`, `M3*4*3`; all cost the same. Needs `inserts` |
| `qty` | 1 | pieces |
| `build` | `standard` | `expedited` |

The form also asks for the box (JLC's or a blank one). Both cost the same, so there is no key for it.

`jlcq materials` lists every material with its rate, colours, finishes and size limit. `jlcq materials --json` gives all
of it to a program.

## Materials

With the names that `material` takes:

| Technology | Materials |
|---|---|
| SLA (resin) | `9600-resin`, `9000he-resin`, `8228-resin`, `ledo-6060-resin`, `cby-resin`, `grey-resin`, `black-resin`, `jlc-black-resin`, `imagine-black`, `jlc-temp-resin`, `8001-resin` (transparent or translucent), `x-resin` (colour at random, up to 5 pieces) |
| MJF (nylon) | `pa12-hp-nylon`, `pa12s-hp-nylon`, `pa11-hp-nylon`, `pac-hp-nylon` (full colour) |
| SLS (nylon) | `3201pa-f-nylon`, `3301pa-nylon`, `1172pro-nylon`, `3401gb-nylon` (glass-filled) |
| FDM (plastic) | `pla-p`, `pla-c` (rainbow), `abs`, `asa`, `pc-abs`, `abs-esd`, `pa12-cf`, `ppa-cf`, `tpu-plastic`, `peba`, `peek`, `pekk` |
| WJP (full-colour resin) | `full-color-resin`, `full-color-tough-resin` |
| SLM (metal) | `316l` (steel), `titanium-tc4`, `aluminum-6061` |
| BJ (metal) | `bj-316l` (steel), up to 100 mm |

Read from the form on 2026-12-24. Infill, layer height and tolerance aren't on the form, so there is nothing to choose.

## What makes the price

Per piece, in this order:

1. **Weight times rate.** Volume × density × the material's rate per gram, at least the material's minimum. In 9600 Resin
   that is $0.06 per gram and $0.32 at least. The volume is the material's own: a hollow part costs less.
2. **Large parts** pay for the box around them too, from 60 to 200 mm on, depending on the material.
3. **Finishes.** Sanding is free, except on the three black resins, where it goes by volume. Dyeing black nylon is free.
   Painting, oiling, clear dyeing and anodizing go by surface, fine sanding by volume, each with a minimum. Polishing and
   tumbling cost the same for every part.
4. **Threaded inserts**: about $0.53 each, at least $1.05 a piece. The only piece with inserts in an order pays at
   least $2.11. The form shows finishes and inserts as one amount, and so does `jlcq`; the note beside it has the parts.
5. **Hollow parts in BJ-316L** that fill less than half of their box pay a fee of up to $5.26.

There is no discount for quantity: ten pieces cost ten times one piece. An expedited build costs a higher rate and a
higher minimum. Painting and most other finishes add one to three days.

All rates are in [`params.toml`](https://github.com/kovalev-org/jlc-quoter/blob/patched/src/jlcq/params.toml) and
[`printing.json`](https://github.com/kovalev-org/jlc-quoter/blob/patched/src/jlcq/printing.json).
[How exact they are](accuracy.md#3d-printed-parts): on 459 quotes that no rule was made from, every price matched to
the cent.

## When there is no price

`jlcq` says `NO PRICE`, tells why, and [exits with code 3](agents.md#exit-codes) where the form gives none:

- the part is too small or too large for the material
- the colour doesn't come with that finish, or the material takes no inserts
- there is no expedited build for that material, size or quantity
- more pieces than JLC3DP takes (X Resin: 5)
- sanding a part whose box is under 1 cm³
- a file with several separate bodies

## What isn't included

- **Charges after an engineer has looked at the part.** [JLC3DP's help page](https://jlc3dp.com/help/article/218-3D-Printing-Special-Charges-Case)
  (2026-09-04) says "starting from $8 per part" for parts of 250 mm and more, and for parts with many thin supports or
  hollow insides. The form never shows these. `jlcq` reminds you from 250 mm on; it can't judge the rest.
- **Whether it can be printed well.** Thin walls, trapped resin and overhangs are JLC3DP's
  [design guideline](https://jlc3dp.com/help/article/3D-Printing-Design-Guideline).
- **Taxes, duties and coupons.** Imagine Black had 40% off on 2026-12-24, which is included and named, since the form shows
  it to everybody.

## Delivery

`--to US` lists what each delivery service costs for the printed parts of the order, or with several quantities the cheapest
one for each. It isn't added to the total. Every part needs its size, because JLC3DP charges by the packed weight: the
weight of the parts or, if that is more, their box in cm³ / 5000, plus 40% and the parcel.

- 20 countries, up to 5 kg: US, CA, MX, BR, GB, DE, FR, ES, IT, NL, CH, SE, PL, AU, NZ, JP, KR, SG, TH, IN.
- These are the regular prices of 2026-12-24. The form can show lower ones for a new customer's first orders.
- "DDP" in the name of a service means that JLC3DP collects the import duty and tax with your order and pays them for you
  ([its page about the US](https://jlc3dp.com/help/article/us-tariff-policy-faq)). They aren't in these prices, with DDP or
  without.
- Some cheap services take small orders only, so they disappear when the total grows.
- Boards and prints in one order: `--to` counts the prints only.
