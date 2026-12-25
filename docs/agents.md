# For agents and scripts

Everything `jlcq` knows is available without a screen: as JSON on the command line, or as JavaScript calls on the
browser pages. Nothing here places an order or contacts a person at JLCPCB.

Every page of this documentation is also there as Markdown (this one is `agents.md`). [`llms.txt`](llms.txt) lists them,
and [`llms-full.txt`](llms-full.txt) holds all of them in one file.

## Command line

No installation is needed with [uv](https://docs.astral.sh/uv/):

```sh
uvx --from git+https://github.com/kovalev-org/jlc-quoter@patched jlcq print bracket.stl --json
uvx --from "jlcq[step] @ git+https://github.com/kovalev-org/jlc-quoter@patched" jlcq print bracket.step --json
```

The commands below leave that prefix out. On a Linux system without a desktop, STEP files also need
`sudo apt-get update && sudo apt-get install -y libgl1`. If `print` is an "invalid choice", uv has kept an older version:
add `--refresh` after `uvx`.

| Task | Command |
|---|---|
| Printed part | `jlcq print bracket.stl -s material=pa12-hp -q 1,10 --json` |
| Printed part from numbers | `jlcq print -s volume_cm3=20 -s size=40x30x20 -s area_cm2=58 --json` |
| The same part in every material | `jlcq print bracket.stl --compare --json` |
| All materials, colours, finishes and limits | `jlcq materials --json` |
| Bare board from numbers | `jlcq pcb -s layers=4 -s size=80x60 -s qty=10 --json` |
| Board with or without assembly | `jlcq quote gerbers.zip --bom bom.csv --cpl positions.csv -q 5 --json` |
| Everything in one order | `jlcq quote order.toml --to US --json` |

`print` and `quote` take `--to COUNTRY` for the delivery of printed parts, and all three take `--html FILE` for a page to
show to a person. [Order files](orders.md) describe the third kind of input.

With a BOM, `quote` looks up the part numbers at LCSC, jlcsearch and JLCPCB. Nothing else is sent, and `--offline` prevents
it: then only prices from earlier lookups and from the BOM itself count.

### Result

```json
{
  "currency": "USD",
  "excludes": ["shipping", "taxes", "coupons"],
  "orders": [
    {
      "qty": null,
      "total": 1.56,
      "complete": true,
      "items": [
        {
          "kind": "print",
          "title": "3D print 9600 Resin White, sanding x1: bracket.stl",
          "qty": 1, "unit": "piece", "total": 1.56,
          "lines": [{"key": "material", "label": "9600 Resin, White", "amount": 1.56, "note": "1 x 1.56, 26.0 g at $0.06/g"}],
          "warnings": [], "refused": [],
          "material": "9600-resin", "color": "White", "finish": ["sanding"],
          "build_hours": 72, "kg": 0.04,
          "spec": {"inserts": 0, "insert_size": "", "build": "standard", "volume_cm3": 19.98, "area_cm2": 58.03,
                   "size": [40, 30, 20], "bodies": 1, "other_inserts": false}
        }
      ],
      "print_prices_read": "2026-12-24",
      "print_build_hours": 72
    }
  ]
}
```

- `orders` has one entry for each quantity in `-q`.
- `kind` is `pcb`, `assembly` or `print`. `assembly` items also have `tier` and, with a BOM, `parts`.
- **`total` is `null` when something has no price** or JLC doesn't offer it, and `complete` is then `false`. Report that;
  don't add up the other lines and call it the price. `refused` says why JLC doesn't take the order. If it is empty in every
  item, a part on the BOM has no price: it has `price_from: "none"` in `parts`, and `warnings` names it.
- `warnings` holds what the price leaves out or assumes, such as a mesh that isn't closed, and the sentences of `refused`
  again. Pass them on.
- The `spec` of a printed part has what was measured in its file. `kg` is the weight JLC3DP reckons with for the delivery, of
  all pieces and with 40% on top; `null` if the size is unknown.
- With `--to`, `print_delivery` has `kg` and `services`, cheapest first. It isn't part of `total`. If `services` is empty,
  `note` says why. It is missing when an item has no price or nothing is printed.
- With `--compare`, each printed item also has `materials`: for every material `standard` and `expedited` with `total` and
  `hours`, or `total: null` and `why`. These are the prices of the `color` and `finish` named there, the ones the form starts
  with, and without inserts. `total`, `complete` and the exit code still speak of the material you asked for.
- With several quantities, one that makes no sense, such as 0, has an `error` and no items. One that JLC doesn't sell, such
  as 7 boards, is in `refused`.

`jlcq materials --json` has `materials`, a record by name. `materials["pa12-hp-nylon"].colors["Black"].finishes` maps each
finish to its looks: write `finish/look`, or only the finish if the list is empty. `none` is possible unless `required` names
a finish.

### Exit codes

| Code | Meaning |
|---|---|
| 0 | Every price is there. |
| 1 | An error: a missing file, an option that doesn't exist, an unreadable model. The reason is on stderr, and nothing on stdout. |
| 2 | The command line is wrong. The reason is on stderr. |
| 3 | The result was printed, but something in it has no price or can't be ordered that way. |

## Browser

Open the [3D print page](app/prints.html) or the [board page](app/) and call `window.jlcq`. The first call waits until the
pricing engine has loaded, a few seconds. Files stay in the browser.

### Printed parts

```js
const order = await window.jlcq.print([
  { file: stlFile, material: "pa12-hp", qty: 10 },
  { volume_cm3: 20, area_cm2: 58, size: "40x30x20", finish: "none" },
], { to: "US" })
const catalogue = await window.jlcq.materials()
```

A part is an object with `file` or with the numbers, and any of the [print options](prints.md#options). `file` is a `File`: its
name tells the type. STEP is [less exact here](accuracy.md#3d-printed-parts) than on the command line.

`order` is one entry of `orders` above, with `materials` in every item and a `url` that shows the same order, delivery
country included, to somebody else. The link holds the parts as numbers, not their model files. The call throws where the
command line exits with 1, such as for an unknown material or a broken file.

### Boards

```js
const board = await window.jlcq.quote({
  name: "Controller", quantity: 5, lookupParts: true, assembly: "auto",
  files: { gerbers: zipFile, bom: bomFile, cpl: cplFile },     // or design: a .kicad_pcb file
})
const many = await window.jlcq.batch([left, right])            // the same input for several boards
const other = await window.jlcq.reprice({ finish: "enig", qty: 10 })    // the same files with other options
const shown = window.jlcq.current()                            // what the page shows now
const parts = await window.jlcq.parts(["C14663", "C356849"])   // catalogue data of parts
const review = await window.jlcq.share()                       // { url, filename }
```

Files can be `File` or `Blob` objects, or base64 text without a prefix.

- `price` is the price of the order, or `null`. `status` says why it is: `partial`, a part has no price (see `missing_prices`),
  or `refused`, JLCPCB doesn't take the order (see `refused`). `total` is only the sum of the lines: don't pass it on as a
  price when `price` is `null`.
- `unsold` has the options found in the files that JLCPCB doesn't sell, such as a copper weight. The board is refused until
  `reprice` sets each of them to something it does sell.
- `assembly` is `auto`, `economic` or `standard`. `lookupParts` sends the LCSC numbers, and nothing else, to
  [jlcsearch](https://jlcsearch.tscircuit.com). Without it, prices come from the BOM or from `catalog`: records keyed by
  part number, as in the command line's `parts.json`.
- Read `settings` and `sources` (what was found, and where), `pcb.lines`, `pcba.lines`, `parts`, `warnings`, `out_of_stock`,
  `unknown_stock` and `not_in_library` (JLCPCB may refuse to place those).
- `switches` has every other choice with its new `price`, `total` and the difference. `reprice` takes the same keys and values.
  Changes add up, those made on the page included: `changes` in the answer has all of them. `quote` starts again from the files.
- Three estimates are made at once: `full_assembly`; `available_assembly` without the parts that are short or have no price,
  with `hand_solder` listing them; and `bare_pcb` for as many bare boards as that order buys (`quantity`). A `total` is `null`
  if a price is missing or JLCPCB doesn't take the order.
- For a panel made by the customer, one unit is one panel. Check `settings.panel` and `count`.
- `share()` puts the report into the link itself, after the `#`. Pass it on whole, and not through a link shortener. If
  `url` is `null` or the link is too long, use `share({ download: true })` and send the file. Whoever has it can read the
  board's outline, parts and prices.
- In `batch`, a board that fails returns `{status: "error", error, name}`, and the last one that worked is shown.
- Stock older than 72 hours counts as unknown, and lookups are kept for 15 minutes.

## Local server

`jlcq web` serves the same pages on `http://127.0.0.1:8765`. An agent on this computer can hand a board to it and give the
person a link that works while the server runs:

```python
from base64 import b64encode
from pathlib import Path
from urllib.request import Request, urlopen
import json

paths = {"gerbers": "gerbers.zip", "bom": "bom.csv", "cpl": "positions.csv"}      # or design: a .kicad_pcb file
files = {key: b64encode(Path(path).read_bytes()).decode() for key, path in paths.items()}
body = json.dumps({"name": "Controller", "qty": 10, "files": files}).encode()
request = Request("http://127.0.0.1:8765/agent", body, {"Content-Type": "application/json"})
with urlopen(request) as response:
    result = json.load(response)
print(result["status"], result["review_url"])
```

Without a server, `jlcq report gerbers.zip --bom bom.csv --cpl positions.csv -q 10 -o board.html` prints this result too and
writes the page to a file (`report_path`). It uses part prices looked up before; add `--lookup` to ask online. Its `total` can
be partial, as in the browser: read `status`. The exit code is 3 unless `status` is `estimated`.
