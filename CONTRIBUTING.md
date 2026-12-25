# Working on jlc-quoter

## Set up

With [uv](https://docs.astral.sh/uv/) and Node 24:

```sh
uv run --extra step pytest -q             # without --extra step, the STEP tests are skipped
node --test tests/browser.test.mjs
uv run jlcq print bracket.stl
```

Or in a container, with nothing installed and no network:

```sh
podman build -t jlcq-dev .
podman run --rm --network none -v "$PWD:/src:ro" jlcq-dev pytest -q -p no:cacheprovider
podman run --rm --network none -v "$PWD:/src:ro" jlcq-dev python -m jlcq.cli print bracket.stl
```

## Where things are

| | |
|---|---|
| `src/jlcq/params.toml` | every rate and rule of the prices, with its source. Any number can be addressed as `a.b.0.c` |
| `src/jlcq/printing.json`, `delivery.json` | JLC3DP's catalogue and delivery prices, written by `scripts/read_jlc3dp.mjs` |
| `src/jlcq/model.py`, `printing.py` | the prices: boards and assembly; printed parts |
| `src/jlcq/jobs.py` | from an order file to its quotes |
| `src/jlcq/detect.py`, `gerbers.py`, `pads.py`, `placements.py` | what KiCad, Gerber and placement files say |
| `src/jlcq/shape.py` | volume, surface and size of a 3D model |
| `src/jlcq/bom.py`, `parts.py` | the BOM, and looking up LCSC numbers |
| `src/jlcq/cli.py`, `web.py`, `web/` | the command line, the local server, the browser pages |
| `src/jlcq/calibrate.py` | recorded quotes and fitting rates to them |
| `src/jlcq/boards.py`, `gerber.py`, `probe.py` | blank boards to upload, and plans of what to read |
| `observations/` | recorded quotes; raw captures in `raw/` |
| `docs/` | the documentation, also the source of the website |

[Report or record a price](docs/observations.md) explains how a quote is recorded and when a rate or a rule should change.

## Read JLC3DP's catalogue again

```sh
podman run --rm -v "$PWD:/src" -w /src docker.io/library/node:24-slim node scripts/read_jlc3dp.mjs            # compare
podman run --rm -v "$PWD:/src" -w /src docker.io/library/node:24-slim node scripts/read_jlc3dp.mjs --write
```

It takes 4 minutes, and 10 with `--delivery` for the delivery prices. It exits with code 1 when something differs. It runs a script from
JLC3DP's page to read the data in it, so use the container. After `--write`, the tests show which recorded prices no longer
match: keep the rates of that day as `[[superseded]]` entries in `params.toml`.

A new finish needs a rule under `[printing.finishes]` in `params.toml`. Until it has one, `jlcq` refuses to price it.

## Build the website

```sh
packages=$(mktemp -d)
npm install --prefix "$packages" --ignore-scripts pyodide@0.27.7 occt-import-js@0.0.23
uv run python scripts/build_pages.py "$packages/site" "$packages/node_modules"
python3 -m http.server --directory "$packages/site"
```

The documentation lands at the root and the browser app in `app/`. The app runs the same Python code in the browser, through
Pyodide, and reads STEP files with occt-import-js. Publish the folder as the `gh-pages` branch.

## Test boards

`scripts/make_test_boards.py` makes the boards in `tests/data/`. It needs KiCad 10's `kicad-cli`.

## Reading prices from JLCPCB's order page

The page is a Vue app, and a browser's developer tools show everything it calculates with.

**Bare boards**, on `cart.jlcpcb.com/quote`:

- The `Quote` component's state holds `form` (the options) and `countPrice` (the answer). The breakdown is in
  `countPrice.orderCountTolls`, service fees in `countPrice.serviceFeeVoList`.
- Setting `form.stencilCounts` (the quantity) recalculates by itself. The dimensions, `form.stencilWidth` and
  `form.stencilLength`, need a call to `dimensionsBlur()`. Click the buttons for the other options, and read
  `countPrice.shoppingItemDetail.customerOrderDetail` to see what was priced.
- Some choices stay behind: 4 layers force plugged vias, epoxy vias leave the via plating selected, and big orders can keep
  a paid build time (`achieveMoney`). `scripts/jlc_to_obs.py` removes the last two and turns captured JSON into
  recorded quotes.

**Assembly**, on `cart.jlcpcb.com/smt-order/?pcbFileNo=…`, once a board, BOM and placement file are uploaded and the "Quote
& Order" step has been reached:

- `window.webpackJsonp` exposes the page's calls: `GET /newShoppingCart/pcbGoods/temp/info` and
  `POST /newShoppingCart/calculation` in module 325, and `I.post` in module 1 for others.
- The price uses a saved temporary board. To change the quantity, size, panel, finish or tier, post a changed copy to
  `/newShoppingCart/temp/pcbGoods/add` and calculate with the new `pcbGoodsAccessId`. This is a temporary record, not the cart.
- Panels: `customerSestencilType = 3`, `sestencilCountX/Y` (X runs along the length), `technicsSize = 5` (rail width),
  `needTechnics = 2 | 3 | 4` (rails on all sides, width sides, length sides).
- The BOM is fixed by the upload. Changing the side of the assembly this way loses it: set the side on the quote page.
- `scripts/jlc_pcba_to_obs.py` turns the captured rows into recorded quotes.
