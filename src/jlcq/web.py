"""Loopback-only quote workspace. Quotes share the CLI's model and offline parts cache."""
import base64
import json
import math
import secrets
import tempfile
import traceback
import zipfile
from dataclasses import asdict
from pathlib import Path
from urllib.parse import parse_qs

from .jobs import EXCLUDES, _job_quotes, measure, order_json, quote_order, replace_unsold
from .detect import detect, pcb_fields
from .model import PcbSpec, PcbaSpec, assumed_finish
from .parts import PartDB
from .printing import catalogue

STATIC = Path(__file__).with_name("web")
LIMIT = 32 * 1024 * 1024
SAMPLE = dict(smt_joints=124, tht_joints=4, unique_basic=8, unique_extended=3)
ASSEMBLY = ("tier", "sides", "stencil_sides", "smt_joints", "tht_joints", "extra_smt_joints",
            "extra_tht_joints", "pre_reflow_joints", "unique_basic", "unique_extended",
            "unique_preferred", "parts_cost", "xray_components", "confirm_placement",
            "nitrogen", "flex", "edge_rails", "depanel", "baking")


def schema(params):
    pcb = asdict(PcbSpec())
    pcba = {k: v for k, v in asdict(PcbaSpec()).items() if k in ASSEMBLY}
    pcba.update(tier="auto", edge_rails=False)
    pcb["auto_confirm_file"] = None
    choices = {k: list(v) for k, v in params["pcb"]["options"].items() if k != "flags"}
    for key in ("thickness", "outer_copper_oz", "inner_copper_oz", "outline_tolerance"):
        choices[key] = list(map(float, choices[key]))
    choices.update(layers=list(map(int, params["pcb"]["layers"])), min_via=[None, *choices["min_via"]],
                   impedance_tolerance=[20, 10], countersink=[None, 90, 135],
                   panel=["none", "jlc", "customer"], rails=["none", "x", "y", "both"],
                   auto_confirm_file=[None, True, False], flying_probe=[None, True, False], nitrogen=[None, True, False],
                   tier=["auto", "economic", "standard"], sides=[1, 2], stencil_sides=[None, 1, 2],
                   base_material=["fr4"])
    return dict(pcb=pcb, pcba=pcba, choices=choices, sample=SAMPLE)


class Workspace:
    def __init__(self, root, params):
        self.root, self.params = root, params
        self.schema = schema(params)
        self.files, self.cache = {}, {}
        self.db = PartDB(offline=True)

    def upload(self, data):
        files = {}
        folder = self.root / secrets.token_hex(16)
        folder.mkdir()
        for key, name in dict(gerbers="board.zip", design="board.kicad_pcb", bom="bom.csv", cpl="cpl.csv").items():
            if data.get(key):
                path = folder / name
                path.write_bytes(base64.b64decode(data[key], validate=True))
                files[key] = name
        if "cpl" in files and "bom" not in files:
            raise ValueError("Include a BOM with the placement file.")
        if not files:
            raise ValueError("Choose production files first.")
        if "gerbers" in files:
            with zipfile.ZipFile(folder / files["gerbers"]) as z:
                if len(z.filelist) > 500 or sum(i.file_size for i in z.filelist) > 4 * LIMIT:
                    raise ValueError("Uncompressed Gerbers exceed 128 MB or 500 entries.")
        paths = [folder / files[k] for k in ("design", "gerbers") if k in files]
        pcb, warnings, sources, unsold = {}, [], {}, {}
        if paths:
            report = detect(paths)
            self.artwork = report.facts.get("artwork")
            pcb = pcb_fields(report)
            sources = {f.key: ("Assumed" if f.source == "default" else f.source) for f in report.findings}
            for key in ("width_mm", "height_mm"):
                sources[key] = sources.get("size", "Assumed")
            if "size" not in pcb:
                raise ValueError("No board size detected. Include the outline.")
            pcb["width_mm"], pcb["height_mm"] = map(float, pcb.pop("size").split("x"))
            if "bom" in files and pcb.get("panel") == "customer":
                pcb.update(panel_x=1, panel_y=1)
                warnings.append("Assuming the BOM covers the entire customer panel. Quantity counts panels.")
            warnings.extend(report.warnings)
            defaults = [f.key.replace("_", " ") for f in report.findings if f.source == "default"]
            if defaults:
                warnings.append("Defaults for missing fields: " + ", ".join(defaults))
            found = dict(pcb)
            colors, unsold = replace_unsold(pcb, self.params)
            sources.update({key: "Assumed" for key in pcb if pcb[key] != found[key]})
            warnings.extend(colors)
            if "bom" in files and any(f.key == "finish" and f.source == "default" for f in report.findings):
                pcb["finish"] = assumed_finish(pcb, self.params)
        elif "bom" in files:
            warnings.append("BOM only. Check the board dimensions and fabrication settings.")
            pcb["finish"] = "hasl_lead_free"
        self.root = folder
        self.files, self.cache = files, {}
        return dict(pcb=pcb, warnings=warnings, bom="bom" in files, sources=sources, unsold=unsold)

    def validate(self, section, values):
        allowed = self.schema[section]
        for k, v in values.items():
            if k not in allowed:
                raise ValueError("Unknown field " + k)
            choices = self.schema["choices"].get(k)
            if choices:
                if k == "base_material" and isinstance(v, str):
                    continue
                if v not in choices:
                    raise ValueError(f"Unsupported {k}: {v}")
            elif isinstance(allowed[k], bool):
                if not isinstance(v, bool):
                    raise ValueError("Invalid switch")
            elif type(v) not in (float, int) or not math.isfinite(v) or v < 0 or v > 1e8:
                raise ValueError("Invalid value for " + k)
            elif isinstance(allowed[k], int) and k not in ("rail_mm",) and int(v) != v:
                raise ValueError("Enter a whole number for " + k)
            if k in ("width_mm", "height_mm", "qty", "panel_x", "panel_y", "designs") and v <= 0:
                raise ValueError(k + " must be positive")

    def calculate(self, data):
        """data: pcb and pcba (their settings), enabled (assembly) and, from an upload, unsold (see replace_unsold)"""
        pcb, assembly = dict(data["pcb"]), dict(data["pcba"])
        self.validate("pcb", pcb)
        self.validate("pcba", assembly)
        enabled = data["enabled"]
        if pcb.get("auto_confirm_file") is None:
            pcb.pop("auto_confirm_file", None)
        spec = PcbSpec.from_dict(pcb)
        count = spec.qty * spec.boards_per_panel
        if enabled:
            if pcb.get("flying_probe") is None:
                pcb.pop("flying_probe", None)
            if "bom" in self.files:
                assembly = {k: v for k, v in assembly.items() if k in
                            ("tier", "nitrogen", "confirm_placement", "flex", "edge_rails", "depanel",
                             "baking", "pre_reflow_joints")}
                assembly.update(self.files)
                pcb["detect"] = False
            else:
                assembly["parts_cost"] *= count
            if not assembly.get("edge_rails"):
                assembly.pop("edge_rails", None)       # off isn't "the board has rails": keep the reminder
        job = {"pcb": pcb, "pcba": assembly if enabled else {}}
        # With the number of boards to assemble, the PCB order is rounded up to a quantity JLC sells.
        spec, pq, aq, stats = _job_quotes(job, self.root, self.params, count if enabled else None,
                                          self.db, cache=self.cache)
        unsold = data.get("unsold", {})
        for key, why in unsold.items():
            pq.refuse(why, key)
        total = round(pq.total + (aq.total if aq else 0), 2)
        warnings = pq.warnings + (aq.warnings if aq else []) + (stats.warnings if stats else [])
        ordered = spec.qty * spec.boards_per_panel
        if ordered > count:
            warnings.append(f"JLC sells PCBs in fixed quantities. The price covers {ordered} for {count} assembled.")
        if enabled and not stats and not assembly.get("parts_cost"):
            warnings.append("Component cost is $0. Enter the order's parts cost or import a BOM.")
        refused = {**pq.refused, **(aq.refused if aq else {})}
        incomplete = bool(aq and aq.incomplete)
        return dict(total=total, price=None if refused or incomplete else total, count=count, pcb_qty=spec.qty,
                    status="refused" if refused else "partial" if incomplete else "estimated",
                    pcb=asdict(pq), pcba=asdict(aq) if aq else None,
                    parts=[asdict(line) for line in stats.lines] if stats else [],
                    tier=aq.tier if aq else None,
                    incomplete=incomplete,
                    not_in_library=stats.not_in_library if stats else [],
                    warnings=warnings, refused=refused, unsold=unsold)

    def alternatives(self, data, *, allow_partial=False, known=None):
        key = data["key"]
        section = "pcb" if key in self.schema["pcb"] else "pcba"
        default = self.schema[section][key]
        choices = self.schema["choices"].get(key, [True, False] if isinstance(default, bool) else [default])
        if known is None:       # already true of the current order, whatever this choice is
            known = self.calculate(data)["refused"]
        rows = []
        unsold = {k: why for k, why in data.get("unsold", {}).items() if k != key}
        for value in choices:
            variant = {**data, section: {**data[section], key: value}, "unsold": unsold}
            try:
                result = self.calculate(variant)
                unavailable = next((w for k, w in result["refused"].items() if k not in known), None)
                rows.append(dict(value=value, tier=result["tier"], warning=unavailable,
                                 total=None if (result["incomplete"] and not allow_partial) or unavailable else result["total"]))
            except ValueError as e:
                rows.append(dict(value=value, total=None, warning=str(e)))
        return rows

    def quote(self, data):
        result = self.calculate(data)
        def compare(section, key, value):
            variant = {**data, section: {**data[section], key: value}}
            try:
                alt = self.calculate(variant)
                return None if alt["incomplete"] or alt["refused"].keys() - result["refused"] else alt["total"]
            except ValueError:
                return None
        result["impact"] = {}
        for section in ("pcb", "pcba"):
            if section == "pcba" and not data["enabled"]:
                continue
            for key, value in data[section].items():
                default = self.schema[section][key]
                if value != default:
                    alt = compare(section, key, default)
                    if alt is not None:
                        result["impact"][key] = round(result["total"] - alt, 2)
        result["breaks"] = {q: compare("pcb", "qty", q) for q in sorted({5, 10, 25, 50, 100, data["pcb"]["qty"]})}
        return result


def print_request(method, data, params):
    """What the page for printed parts asks: the catalogue, or an order's prices."""
    if method == "materials":
        return catalogue(params)
    if any("file" in part for part in data["parts"]):
        raise ValueError("measure the model file first and pass its volume_cm3, area_cm2 and size")
    order = order_json(None, quote_order({"print": data["parts"]}, Path(), params, None), data.get("to"), params, compare_prints=True)
    return dict(order, currency="USD", excludes=EXCLUDES)


def serve(params, port=8765):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    reports, sessions = {}, {}

    class Handler(BaseHTTPRequestHandler):
        def respond(self, data, mime="application/json", status=200):
            body = data if isinstance(data, bytes) else json.dumps(data).encode()
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            page = "text/html; charset=utf-8"
            assets = {"/": ("index.html", page), "/prints.html": ("prints.html", page), "/prints.js": ("prints.js", "text/javascript"),
                      "/app.js": ("app.js", "text/javascript"), "/style.css": ("style.css", "text/css")}
            if self.path == "/schema":
                self.respond(schema(params))
            elif self.path in assets:
                name, mime = assets[self.path]
                self.respond((STATIC / name).read_bytes(), mime)
            else:
                self.send_error(404)

        def do_POST(self):
            origin = f"http://127.0.0.1:{self.server.server_port}"
            local = (origin, origin.replace("127.0.0.1", "localhost"))
            agent = self.path == "/agent" and not self.headers.get("Origin")
            if self.headers.get("Host") not in [url[7:] for url in local]:
                return self.send_error(403)
            if not agent and self.headers.get("Origin") not in local:
                return self.send_error(403)
            path, _, query = self.path.partition("?")
            model = path == "/measure"              # comes as it is, everything else in JSON
            if self.headers.get_content_type() != ("application/octet-stream" if model else "application/json"):
                return self.send_error(415)
            try:
                length = int(self.headers["Content-Length"])
                limit, files = (4 * LIMIT, "128 MB") if model else (LIMIT, "24 MB of files")       # base64 adds a third
                if not 0 < length <= limit:
                    # A browser reads the answer only after it has sent everything
                    while length > 0 and (chunk := self.rfile.read(min(length, LIMIT))):
                        length -= len(chunk)
                    raise ValueError(f"Upload less than {files}.")
                body = self.rfile.read(length)
                if model:
                    return self.respond(measure(parse_qs(query)["name"][0], body))
                data = json.loads(body)
                if not isinstance(data, dict):
                    raise ValueError("Expected a JSON object.")
                if self.path in ("/materials", "/print"):
                    return self.respond(print_request(self.path[1:], data, params))
                if self.path == "/reprice":
                    from .reports import reprice
                    workspace = sessions.get(data.get("id"))
                    if not workspace:
                        raise ValueError("Report expired. Read the files again.")
                    return self.respond(reprice(workspace, data.get("changes", {})))
                if self.path == "/review":
                    result = reports.get(data.get("id"))
                    if not result:
                        raise ValueError("Report expired. Ask your agent for a new report.")
                    return self.respond(result)
                if self.path != "/report" and not agent:
                    return self.send_error(404)
                from .reports import analyze
                with tempfile.TemporaryDirectory(dir=tmp) as root:
                    ws = Workspace(Path(root), params)
                    result = analyze(ws, data)
                token = secrets.token_urlsafe(24)
                result["id"] = token
                ws.artwork = None
                ws.db = None
                ws.cache = {k: v for k, v in ws.cache.items() if isinstance(k, tuple) and k[0] in ("bom", "pads")}
                sessions[token] = ws
                if agent:
                    reports[token] = result
                    return self.respond(dict(result, review_url=origin + "/#review=" + token))
                self.respond(result)
            except (LookupError, ValueError, TypeError, OSError, zipfile.BadZipFile, ArithmeticError) as exc:
                self.respond({"error": str(exc) or "Invalid production files"}, status=400)
            except Exception as exc:
                traceback.print_exc()
                self.respond({"error": f"Could not quote these files ({type(exc).__name__}: {exc})"}, status=500)

    with tempfile.TemporaryDirectory() as tmp, ThreadingHTTPServer(("127.0.0.1", port), Handler) as server:
        print(f"JLC Quoter at http://127.0.0.1:{server.server_port}  (Ctrl+C to stop)", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
