# Order files

An order file keeps everything about an order in one place: the board, its assembly and any number of printed parts. It
is a [TOML](https://toml.io) file, and paths in it are relative to the file.

```toml
# order.toml
[pcb]                               # see "Price a circuit board"
gerbers = "gerbers.zip"             # or design = "board.kicad_pcb"
qty = 10
finish = "enig"                     # what you set wins over what is read from the files

[pcba]                              # see "Price an assembled board"
bom = "bom.csv"
cpl = "positions.csv"
qty = 10

[[print]]                           # see "Price a 3D printed part"; one section per part
file = "lid.stl"
material = "pa12-hp"
finish = "dyeing"
per_board = 1                       # one for each board

[[print]]
name = "Knob"
volume_cm3 = 4
area_cm2 = 20
size = "20x20x15"
material = "8228"
finish = "spray-painting/matte/red"
qty = 25
```

```sh
jlcq quote order.toml
jlcq quote order.toml -q 5,10,50                 # price breaks for this many boards
jlcq quote order.toml -s pcb.finish=enig         # change one value of [pcb] or [pcba] for this run
jlcq quote order.toml --to DE                    # with delivery of the printed parts
jlcq quote order.toml --html order.html          # also as a web page
jlcq quote order.toml --json                     # for programs
```

All three sections are optional, but there has to be at least one.

## Sections

**`[pcb]`** takes the [board options](boards.md#options), plus:

- `gerbers`, `design`: files to read the options from. A list is fine. Without them, those of `[pcba]` are read;
  `detect = false` turns that off.

**`[pcba]`** takes the [assembly options](assembly.md#more-options), plus:

- `bom`, `cpl`: the parts and their placement
- `gerbers`, `design`: files to count each part's pads in
- `[pcba.joints]`: pads per placement for single parts, as `C356849 = 43`

**`[[print]]`**, with double brackets because an order can have several, takes the [print options](prints.md#options), plus:

- `file`: the model. Without it, set `volume_cm3`, `size` and `area_cm2`.
- `name`: shown in the result instead of the file name
- `per_board`: pieces for each board, in place of `qty`

## Quantities

`-q` sets the number of boards. Printed parts follow it with `per_board` and keep their own `qty` otherwise. In an order
without boards, `-q` sets the pieces of every part.

For [panels](boards.md#panels) of bare boards, `-q` counts the panels, as JLCPCB's form does; with a `[pcba]` section it
counts the boards. `per_board` counts boards either way.

JLCPCB sells bare boards in fixed quantities. To assemble 7, write `qty = 7` under `[pcba]` and `qty = 10` under `[pcb]`, or
use `-q 7`: either way the price covers all 10 boards.

## The web page

`--html FILE` writes the order as a single page that opens without a server or a network. It holds sizes, part names and
prices, so treat it like the order itself. `jlcq report gerbers.zip --bom bom.csv` writes another kind of page for one
board, with a drawing of it and the price of every other choice.
