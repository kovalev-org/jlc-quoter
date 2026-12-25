<img src="assets/icon.svg" width="64" height="64" alt="">

# jlc-quoter

What JLCPCB charges for circuit boards, their assembly and 3D printed parts, worked out on your own computer from your
production files. Every fee is on its own line, and the rates are checked against 4,427 real quotes.

**[Try it in the browser](https://kovalev-org.github.io/jlc-quoter/app/)** ·
**[3D printed parts](https://kovalev-org.github.io/jlc-quoter/app/prints.html)** ·
**[Documentation](https://kovalev-org.github.io/jlc-quoter/)**

```sh
uv tool install "jlcq[step] @ git+https://github.com/kovalev-org/jlc-quoter@patched"

jlcq quote gerbers.zip --bom bom.csv --cpl positions.csv    # five assembled boards
jlcq quote board.kicad_pcb -q 5,10,50                       # price breaks for the bare board
jlcq print bracket.stl --compare                            # a printed part in every material
jlcq quote order.toml --to US                               # boards and printed parts in one order
```

| | Covers | Checked against |
|---|---|---|
| Boards | FR-4 with 1, 2, 4 or 6 layers, every option on the form, panels | 1,556 quotes, all to the cent |
| Assembly | Economic and Standard, parts, spares, edge rails, fixtures, X-ray | 240 quotes, 233 to the cent, 1 off by $22.17 |
| 3D printed parts | 38 materials, every colour, finish and insert, expedited builds, delivery to 20 countries | 2,604 quotes, all to the cent, 459 of them never used for the rules |

Prices are in US dollars, without shipping, duties, taxes and coupons, as the forms showed them in December 2026. JLCPCB can add
a charge after its staff have looked at your files. [How exact the numbers are](docs/accuracy.md) has the details.

## Documentation

[Circuit boards](docs/boards.md) · [Assembly](docs/assembly.md) · [3D printed parts](docs/prints.md) ·
[Order files](docs/orders.md) · [Accuracy](docs/accuracy.md) · [Report a price](docs/observations.md) ·
[Working on the code](CONTRIBUTING.md)

**Agents and scripts:** [docs/agents.md](docs/agents.md) has the JSON output, exit codes and browser interface. The same is
online as [llms.txt](https://kovalev-org.github.io/jlc-quoter/llms.txt) and in one file as
[llms-full.txt](https://kovalev-org.github.io/jlc-quoter/llms-full.txt).

## Credit

[RaemondBW](https://github.com/RaemondBW) wrote the original [jlc-quoter](https://github.com/RaemondBW/jlc-quoter): the board
and assembly prices, the file readers and the browser app. This fork adds 3D printed parts, mixed orders and the documentation
site. It has no connection to JLCPCB, JLC3DP or LCSC.
