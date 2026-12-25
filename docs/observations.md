# Report or record a price

The estimates are as good as the quotes they were made from. If JLCPCB's form shows another price than `jlcq`, that quote
is worth keeping.

What counts is the options you chose, the date, the price and its breakdown. No design files are needed. For a printed part,
give the volume, surface and size that the form shows. Write the quote into a file as below, let `jlcq` check it, and send it
as a [pull request](https://github.com/kovalev-org/jlc-quoter/pulls) that adds the file to `observations/`.

## A recorded quote

```toml
[[quote]]
name = "2L 100x100 q30"
date = "2026-12-07"
kind = "pcb"                 # pcb, pcba or print
[quote.spec]                 # the options, as in an order file
layers = 2
size = "100x100"
qty = 30
[quote.observed]             # what the form showed: the total, and any lines of the breakdown
total = 7.9

[[quote]]
name = "bracket in PA12"
date = "2026-12-25"
kind = "print"
[quote.spec]
material = "pa12-hp-nylon"
finish = "dyeing"
volume_cm3 = 19.98           # as the form shows it, not as another program measures it
area_cm2 = 58.03
size = "40x30x20"
[quote.observed]
total = 7.53
hours = 72                   # the build time, if it is there
```

- For `pcba`, the spec is `{ pcb = {…}, pcba = {…} }`.
- The names of the lines are the ones in square brackets in `jlcq`'s output, such as `board`, `material` or `finishing`.
- Record what you saw, also when it looks wrong, and leave out names, order numbers and links.

Then compare:

```sh
jlcq check observations/                     # every recorded number against the model
jlcq check my-quotes.toml --tol 0.1          # mark differences above 0.1%
```

## When something differs

- **A rate has changed.** Correct it in `src/jlcq/params.toml`, and keep the old one there as a `[[superseded]]` entry with
  the last day it was seen, so that older quotes still match. `jlcq calibrate -f 'pcb.layers.2.regimes.*.rate'` fits
  rates to the quotes; add `--write` to save them.
- **JLC3DP has a new material, colour or rate.** `scripts/read_jlc3dp.mjs` reads the form's catalogue again and lists every
  difference from `src/jlcq/printing.json`; `--write` saves it. An old rate goes into `[[superseded]]` too, with a path like
  `printing.materials.imagine-black.discount_percent`. With `--delivery` the script reads the delivery prices.
- **No rate explains it.** Then a rule is missing. Vary one thing at a time until the pattern shows, and write the rule in
  `model.py` or `printing.py`. Afterwards read quotes that you haven't used, and check them too: a rule that fits its own
  quotes proves little.

## Shapes to measure with

- `jlcq boards` writes blank boards and small assembly boards to upload, with a plan of what to vary. `jlcq probe --layers 2`
  prints a plan without files.
- `scripts/make_test_parts.py out/` writes simple 3D shapes whose volume, surface and size are known.

Uploading a file to see the automatic price is all that is needed. Don't order anything and don't ask JLCPCB's staff for
the sake of a measurement. If you read many prices with a script, make one request at a time, with pauses.

[CONTRIBUTING.md](https://github.com/kovalev-org/jlc-quoter/blob/patched/CONTRIBUTING.md) has the setup for working on the code,
and notes on reading prices from JLCPCB's order page.
