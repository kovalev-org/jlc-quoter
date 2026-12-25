"""Interactive design reports for agents and the browser."""
from __future__ import annotations

import base64
import json
import tempfile
from pathlib import Path

from .web import STATIC, Workspace
from .model import FLAG_OPTIONS


def analyze(ws, request):
    example = request.get("example", False)
    qty = request.get("qty", 10 if example else 5)
    if isinstance(qty, bool) or not isinstance(qty, int) or qty < 1:
        raise ValueError("Quantity must be a positive integer.")
    if example:
        supplied = dict(width_mm=80, height_mm=60, layers=4, finish="enig", min_via="0.3")
        from .demo import populate
        populate(ws)
        assembly, unsold = {}, {}
        enabled, warnings = True, []
        sources = {key: "Example" for key in ws.schema["pcb"]}
        name = "Orchid controller"
    else:
        files = request.get("files", {})
        if not isinstance(files, dict):
            raise ValueError("Expected a files object.")
        if not files.get("gerbers") and not files.get("design"):
            raise ValueError("Include a Gerber ZIP or KiCad board for automatic detection.")
        imported = ws.upload(files)
        supplied, assembly, unsold = imported["pcb"], {}, imported["unsold"]
        enabled, warnings = imported["bom"], imported["warnings"]
        sources = imported["sources"]
        name = str(request.get("name") or "Untitled board")[:120]
    data = dict(pcb={**ws.schema["pcb"], **supplied, "qty": qty},
                pcba={**ws.schema["pcba"], **assembly}, enabled=enabled, unsold=unsold)
    if enabled and "assembly" in request:
        data["pcba"]["tier"] = request["assembly"]
    ws.baseline = data
    ws.metadata = dict(name=name, example=example, sources=sources, warnings=warnings)
    ws.quantities = sorted({5, 10, 25, 50, 100, qty})
    # All BOM reads happen before the upload directory is discarded. Later
    # simulations can reuse the derived purchases for either assembly service.
    if enabled:
        for n in ws.quantities:
            for tier in ("standard", "economic"):
                try:
                    ws.calculate(dict(data, pcb=dict(data["pcb"], qty=n), pcba=dict(data["pcba"], tier=tier)))
                except ValueError:
                    if tier != "economic":
                        raise
    return dict(reprice(ws, {}), artwork=getattr(ws, "artwork", None))


def reprice(ws, changes):
    data = {k: dict(v) if isinstance(v, dict) else v for k,v in ws.baseline.items()}
    keys = [k for k in ws.params["pcb"]["options"] if k != "flags"] + list(FLAG_OPTIONS)
    keys.extend(["layers", "flying_probe"])
    if data["enabled"]:
        keys.extend(["tier", "nitrogen", "confirm_placement", "edge_rails", "depanel", "baking"])
    if not isinstance(changes, dict):
        raise ValueError("Expected quote settings")
    for key, value in changes.items():
        if key == "qty":
            if value not in ws.quantities:
                raise ValueError(f"Quantities to choose from: {', '.join(map(str, ws.quantities))}")
        elif key not in keys:
            raise ValueError("Unknown setting")
        section = "pcb" if key in ws.schema["pcb"] else "pcba"
        data[section][key] = value
        data["unsold"].pop(key, None)
    quote = ws.calculate(data)
    known = {**data["unsold"], **quote["refused"]}
    quote["breaks"] = {}
    for n in ws.quantities:
        try:
            alt = ws.calculate(dict(data, pcb=dict(data["pcb"], qty=n)))
            quote["breaks"][n] = None if alt["refused"].keys() - known else alt["total"]
        except ValueError:
            quote["breaks"][n] = None
    quote["warnings"] = list(dict.fromkeys(ws.metadata["warnings"] + quote["warnings"]))
    quote["missing_prices"] = [p["part"] for p in quote["parts"] if p["price_from"] == "none"]
    quote.update(name=ws.metadata["name"], example=ws.metadata["example"], settings=data["pcb"],
                 assembly=data["pcba"], sources=ws.metadata["sources"], changes=changes)
    quote["switches"] = []
    for key in dict.fromkeys(keys):
        section = "pcb" if key in ws.schema["pcb"] else "pcba"
        current = data[section][key]
        if key == "inner_copper_oz" and data["pcb"]["layers"] < 4:
            continue
        if key == "base_material" or (key == "min_via" and data["pcb"]["layers"] == 1):
            continue
        rows = ws.alternatives(dict(data, key=key), allow_partial=True, known=known)
        options = [r for r in rows if r["total"] is not None and (r["value"] != current or key in data["unsold"])
                   and r["value"] is not None]
        if not options:
            continue
        if key == "layers":
            if data["pcb"]["inner_copper_oz"] > .5 or data["pcb"]["backdrill"]:
                options = [r for r in options if r["value"] >= 4]
                if not options:
                    continue
            options.sort(key=lambda r: r["value"] != 2)
        elif key == "finish":
            options.sort(key=lambda r: r["value"] != "hasl_lead_free")
        else:
            options.sort(key=lambda r: (r["total"], r["value"] != ws.schema[section][key]))
        options.sort(key=lambda r: r["price"] is None)
        reference = options[0]
        for opt in options:
            opt["change"] = round(opt["total"] - quote["total"], 2)
        quote["switches"].append(dict(key=key, current=current,
                                     source="Modified" if key in changes else ws.metadata["sources"].get(key, "Default"),
                                     optional=not {key} & {*changes, *data["unsold"]} and key not in ("layers", "finish", "color", "thickness",
                                         "outer_copper_oz", "inner_copper_oz", "via_covering", "min_via", "tier")
                                         and current == ws.schema[section][key],
                                     delta=round(-reference["change"], 2), options=options))
    quote["switches"].sort(key=lambda r: (r["delta"] <= 0, -abs(r["delta"])))
    return quote


def inline(name, script, tag):
    """A page of the app in one file: its style, and `tag` in place of the tag that loads its script."""
    html = (STATIC / f"{name}.html").read_text()
    html = html.replace('<link rel="stylesheet" href="style.css">', '<style>' + (STATIC / "style.css").read_text() + '</style>')
    return html.replace(f'<script src="{script}.js"></script>', tag)


def page(name, variable, data, script=None):
    """A page that shows `data` without a server. No uploads, links to local paths, or executable strings from board data."""
    script = script or name
    payload = json.dumps(data, allow_nan=False).replace("<", r"\u003c")
    return inline(name, script, f"<script>window.{variable}={payload};\n{(STATIC / f'{script}.js').read_text()}</script>")


def standalone(report):
    return page("index", "savedReport", report, script="app")


def agent_report(args, params):
    board = Path(args.board)
    kind = "design" if board.suffix.lower() == ".kicad_pcb" else "gerbers"
    inputs = {kind: board}
    for key in ("bom", "cpl"):
        if path := getattr(args, key):
            inputs[key] = Path(path)
    files = {key: base64.b64encode(path.read_bytes()).decode() for key, path in inputs.items()}
    with tempfile.TemporaryDirectory() as tmp:
        ws = Workspace(Path(tmp), params)
        if args.lookup:
            ws.db.offline = False
        result = analyze(ws, dict(files=files, name=board.stem, qty=args.qty))
        ws.db.save()
    dest = (args.output or board.with_suffix(".quote.html")).resolve()
    dest.write_text(snapshot(ws, result))
    print(json.dumps(dict(result, report_path=str(dest)), allow_nan=False))
    return result


def snapshot(ws, result):
    return standalone(snapshot_data(ws, result))


def snapshot_data(ws, result, decorate=None):
    # Standalone files have no server. Precompute one-change cases and share
    # repeated BOM tables across the many choices with identical purchases.
    simulations, purchases = [], []
    variants = [(s["key"], opt["value"]) for s in result["switches"] for opt in s["options"]]
    variants.extend(("qty", n) for n, total in result["breaks"].items() if total is not None)
    for key, value in variants:
        section = "pcb" if key in ws.schema["pcb"] else "pcba"
        data = dict(pcb=result["settings"], pcba=result["assembly"], enabled=ws.baseline["enabled"],
                    unsold={k: why for k, why in result["unsold"].items() if k != key})
        data[section] = dict(data[section], **{key: value})
        alt = ws.calculate(data)
        alt["warnings"] = list(dict.fromkeys(ws.metadata["warnings"] + alt["warnings"]))
        if decorate:
            alt.update(settings=data["pcb"], assembly=data["pcba"],
                       missing_prices=[line["part"] for line in alt["parts"] if line["price_from"] == "none"])
            decorate(ws, alt)
            alt.pop("catalog", None)
            if "available_assembly" in alt:
                # The saved UI only needs the alternative totals and omitted references.
                alt["available_assembly"].pop("parts", None)
        lines = alt.pop("parts")
        if lines not in purchases:
            purchases.append(lines)
        alt.update(settings=data["pcb"], assembly=data["pcba"], purchaseIndex=purchases.index(lines))
        simulations.append(dict(key=key, value=value, result=alt))
    return dict(result, simulations=simulations, purchases=purchases)
