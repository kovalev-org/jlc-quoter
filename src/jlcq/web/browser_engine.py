"""One active design in the browser worker's in-memory filesystem."""
import base64
import copy
import csv
import gzip
import json
import re
import tempfile
from pathlib import Path

from jlcq.bom import _group_rows, read_bom
from jlcq.jobs import _min_pcb_qty, measure
from jlcq.web import Workspace, print_request
from jlcq.reports import analyze, reprice, snapshot_data

params = json.loads(Path("rates.json").read_text())
workspace = None


def codes(bom):
    return sorted({code for code, *_ in _group_rows(read_bom(base64.b64decode(bom, validate=True)))
                   if re.fullmatch(r"C[0-9]{1,12}", code)})


def stock(ws, q):
    unknown = []
    for part in q["parts"]:
        code = part["part"]
        record = ws.db.data.get(code, {})
        available = record.get("jlc_stock")
        part.update(stock=available, stock_checked_at=record.get("stock_checked_at"),
                    standard_only=record.get("std_only"), xray=record.get("xray"))
        if part["price_from"] == "jlc" and record.get("source"):
            part["price_from"] = record["source"]
        if available is None:
            unknown.append(code)
    return unknown


def reasons(part):
    why = []
    if part["price_from"] == "none":
        why.append("unpriced")
    if part["stock"] is not None and part["stock"] < part["buy"]:
        why.append("insufficient_stock")
    return why


def price(result):
    return None if result["refused"] else result["total"]


def available_quote(ws, q, unknown, bare):
    # Group indices distinguish unnamed rows with the same comment. Keep DNP rows
    # in place so fallback row numbers, CPL references and pooled purchases survive.
    result = q
    kept = list(range(len(q["parts"])))
    hand = []
    source = None
    while any(reasons(p) for p in result["parts"]):
        remaining = []
        for i, p in zip(kept, result["parts"], strict=True):
            why = reasons(p)
            if why:
                hand.append(dict(part=p["part"], refs=p["refs"], quantity=p["per_board"] * q["count"],
                                 stock=p["stock"], required=p["buy"], reasons=why))
            else:
                remaining.append(i)
        kept = remaining
        if not kept:
            result, unknown = bare, []
            break
        if source is None:
            source = read_bom((ws.root / ws.files["bom"]).read_bytes())
            groups = [r["_indices"] for _, _, r, *_ in _group_rows(source)]
        active = {index for i in kept for index in groups[i]}
        alt = copy.copy(ws)
        alt.files = dict(ws.files, bom="available.csv")
        with (ws.root / alt.files["bom"]).open("w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(dict.fromkeys([*source[0], "dnp"])))
            writer.writeheader()
            for i, row in enumerate(source):
                writer.writerow(row if i in active else dict(row, dnp="1"))
        alt.cache = {k: v for k, v in ws.cache.items() if k == "geometry" or k[0] == "pads"}
        result = alt.calculate(dict(pcb=q["settings"], pcba=q["assembly"], enabled=True))
        unknown = stock(ws, result)
    return dict(total=price(result), assembly_tier=result["tier"], incomplete=result["incomplete"],
                unknown_stock=unknown, hand_solder=hand, pcb=result["pcb"], pcba=result["pcba"],
                warnings=result["warnings"], parts=result["parts"])


def enrich(ws, q):
    unknown = stock(ws, q)
    short = [p["part"] for p in q["parts"] if "insufficient_stock" in reasons(p)]
    q.update(quantity=q["count"], per_board=round(q["total"] / q["count"], 2),
             currency="USD", assembly_tier=q["tier"], out_of_stock=short, unknown_stock=unknown,
             catalog=ws.db.data, lookupParts=ws.lookup, includeAlternatives=ws.alternates)
    if ws.lookup and any(not ws.db.data.get(p["part"], {}).get("jlc_detail") for p in q["parts"]):
        q["warnings"].append("Some supplier details are missing. Price breaks, spares, assembly restrictions and X-ray fees may be estimated.")
    if unknown:
        q["warnings"].append("Stock unverified for " + ", ".join(unknown))
    if ws.alternates:
        qty = q["settings"]["qty"]
        if q["pcba"]:               # as many as that order buys: 10 for 7 assembled boards
            qty = _min_pcb_qty(qty, params)
        bare = ws.calculate(dict(pcb=dict(q["settings"], qty=qty), pcba=dict(q["assembly"], edge_rails=False), enabled=False))
        q["bare_pcb"] = dict(total=price(bare), quantity=bare["count"], pcb=bare["pcb"], warnings=bare["warnings"])
        q["full_assembly"] = dict(total=None if q["incomplete"] else price(q), subtotal=q["total"],
                                  incomplete=q["incomplete"], missing_prices=q["missing_prices"],
                                  assembly_tier=q["tier"], out_of_stock=short)
        q["available_assembly"] = available_quote(ws, q, unknown, bare)
    return q


def call(method, payload):
    global workspace
    data = json.loads(payload)
    if method in ("materials", "print"):
        return json.dumps(print_request(method, data, params), allow_nan=False)
    if method == "codes":
        return json.dumps(codes(data["bom"]))
    if method == "snapshot":
        if workspace is None:
            raise ValueError("Create a quote before sharing.")
        q = enrich(workspace, reprice(workspace, data.get("changes", {})))
        q["artwork"] = getattr(workspace, "artwork", None)
        q["sources"] = {**q["sources"], **{k: "Shared selection" for k in q["changes"]}}
        q["changes"] = {}
        q.pop("catalog", None)
        saved = snapshot_data(workspace, q, enrich)
        raw = json.dumps(saved, allow_nan=False, separators=(",", ":")).encode()
        if len(raw) > 64 * 1024 * 1024:
            raise ValueError("Report too large to share. Export JSON instead.")
        packed = base64.urlsafe_b64encode(gzip.compress(raw, compresslevel=5)).decode().rstrip("=")
        return json.dumps(dict(packed=packed, name=q["name"], total=q["total"]))
    if method == "reprice":
        return json.dumps(enrich(workspace, reprice(workspace, data["changes"])))
    if method != "report":
        raise ValueError("Unsupported request")
    temp = tempfile.TemporaryDirectory()
    try:
        ws = Workspace(Path(temp.name), params)
        ws.temp = temp
        ws.lookup = data.get("lookupParts", False)
        ws.alternates = data.get("includeAlternatives", True)
        ws.db.data = {code: dict(record, lcsc=code) for code, record in data.get("catalog", {}).items()
                      if re.fullmatch(r"C[0-9]{1,12}", code)}
        result = json.dumps(enrich(ws, analyze(ws, data)), allow_nan=False)
    except Exception:
        temp.cleanup()
        raise
    if workspace:
        workspace.temp.cleanup()
    workspace = ws
    return result


def call_measure(name, data, step_meshes=None):
    """Both straight from JavaScript: the bytes of the model file and, for STEP, the triangles of each mesh in it"""
    data, step_meshes = (v.to_py() if hasattr(v, "to_py") else v for v in (data, step_meshes))
    return json.dumps(measure(name, bytes(data), step_meshes))
