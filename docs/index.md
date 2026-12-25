# jlc-quoter

What will JLCPCB charge? `jlcq` works out the price of circuit boards, their assembly and 3D printed parts from your
production files, without uploading them, in a second, with every fee on its own line.

**In the browser**, nothing to install:

- [Circuit boards](https://kovalev-org.github.io/jlc-quoter/app/): drop a Gerber ZIP or KiCad board, and a BOM for the assembly
- [3D printed parts](https://kovalev-org.github.io/jlc-quoter/app/prints.html): drop STL, STEP, OBJ or 3MF models

**On the command line**:

```sh
jlcq quote gerbers.zip --bom bom.csv --cpl positions.csv    # five assembled boards
jlcq print bracket.stl --compare                            # a printed part in every material
```

## Install

With [uv](https://docs.astral.sh/uv/getting-started/installation/), one of these:

```sh
uv tool install "jlcq[step] @ git+https://github.com/kovalev-org/jlc-quoter@patched"    # reads STEP files too, 65 MB more
uv tool install "jlcq @ git+https://github.com/kovalev-org/jlc-quoter@patched"
```

`uv tool upgrade jlcq` fetches the latest prices. On a Linux server without a desktop, reading STEP files also needs
`sudo apt update && sudo apt install -y libgl1` (Debian and Ubuntu).

## Find your way

| You want to | Read |
|---|---|
| price a bare board | [Circuit boards](boards.md) |
| add parts and soldering | [Assembly](assembly.md) |
| price a 3D printed part | [3D printed parts](prints.md) |
| put boards and printed parts into one order | [Order files](orders.md) |
| know how far to trust the numbers | [Accuracy](accuracy.md) |
| use it from a script or an AI agent | [For agents and scripts](agents.md) |
| report a price that has changed | [Report or record a price](observations.md) |

## What the numbers are

All prices are in US dollars, without shipping, duties, taxes and coupons. They are what the order forms of
[JLCPCB](https://cart.jlcpcb.com/quote) and [JLC3DP](https://jlc3dp.com/3d-printing-quote) showed in December 2026, to the cent
in nearly every one of the 4,427 recorded quotes. JLCPCB can still add a charge after its staff have looked at your files, and
prices change. The form has the last word.

Where a form gives no price by itself, `jlcq` says so and gives none.

## Who made this

[RaemondBW](https://github.com/RaemondBW) wrote [jlc-quoter](https://github.com/RaemondBW/jlc-quoter): the board and assembly
prices, the file readers and the browser app. This is a [fork](https://github.com/kovalev-org/jlc-quoter) that adds 3D printed
parts, mixed orders and these pages. Neither has any connection to JLCPCB or JLC3DP.
