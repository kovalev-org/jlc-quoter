"""From an order (the sections of a job file) to its quotes, for the command line and the browser."""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from . import bom as B
from .model import (PcbaSpec, PcbSpec, Quote, assumed_finish, economic_refusal, pcba_defaults_from_pcb, quote_pcb,
                    quote_pcba)
from .parts import PartDB
from .printing import PrintSpec, compare, delivery, quote_print
from .shape import read_shape


EXCLUDES = ["shipping", "taxes", "coupons"]


@dataclass
class Item:
    """One thing on the order: the bare boards, their assembly, or one kind of printed part."""
    kind: str            # pcb | assembly | print
    title: str
    qty: int
    unit: str            # board | panel | piece
    quote: Quote
    bom: B.BomStats | None = None
    spec: PrintSpec | None = None


def _min_pcb_qty(n: int, p: dict) -> int:
    """Smallest PCB qty JLC offers that covers n boards."""
    return next((q for q in p["pcb"]["allowed_qty"] if q >= n), n)


def _pads(design=None, gerbers=None, boards: int = 1, apart: float = 0.0) -> dict[str, int]:
    from .pads import count_pads
    pads = count_pads(gerbers, boards, apart) if gerbers else {}
    if design:
        pads.update(count_pads(design))
    return pads


def _detect_files(paths: list[Path]):
    from .detect import detect
    missing = [str(f) for f in paths if not f.exists()]
    if missing:
        raise ValueError(f"not found: {', '.join(missing)}")
    return detect(paths)


def replace_unsold(found: dict, p: dict) -> tuple[list[str], dict[str, str]]:
    """Put the form's default in place of every detected option that JLC doesn't sell. -> notes about the colours and, by
    key, why the others leave the board without a price: it wouldn't be the board of the files."""
    notes, unsold = [], {}
    for key, value in found.items():
        sold = p["pcb"]["options"].get(key)
        if sold and {str(value), str(value).removesuffix(".0")}.isdisjoint(sold):
            name = key.replace("_", " ")
            found[key] = getattr(PcbSpec, key)
            default = str(found[key]).lower()
            if key in ("color", "silk_color"):
                notes.append(f"JLC has no {name} {value}. Assuming {default} until you choose the option you will order.")
            else:
                unsold[key] = (f"JLC has no {name} {value}. Choose the {name} you will order: until then there is no price, and "
                               f"the lines are those of {default}")
    return notes, unsold


def _detected_pcb(pcb_d: dict, a_d: dict, job_dir: Path, p: dict, cache) -> tuple[dict, list[str], dict[str, str]]:
    """Fill [pcb] keys the job doesn't set from pcb.design / pcb.gerbers (or the pcba ones).
    Keys set in the job win. -> these keys, notes, and why there is no price"""
    from .detect import pcb_fields
    srcs = []
    use_assembly = pcb_d.pop("detect", True)
    for key in ("design", "gerbers"):
        value = pcb_d.pop(key, None)
        if not value and use_assembly:
            value = a_d.get(key)
        if value:
            srcs.extend([value] if isinstance(value, str) else value)
    if not srcs:
        return pcb_d, [], {}
    paths = tuple(job_dir / s for s in srcs)
    if paths not in cache:
        cache[paths] = _detect_files(paths)
    rep = cache[paths]
    filled = {k: v for k, v in pcb_fields(rep).items() if k not in pcb_d}
    if "size" not in filled and "size" not in pcb_d and not {"width_mm", "height_mm"} <= pcb_d.keys():
        raise ValueError("No board dimensions detected. Set pcb.size or include the outline.")
    colors, unsold = replace_unsold(filled, p)
    if "finish" in filled and a_d.get("bom") and any(f.key == "finish" and f.source == "default" for f in rep.findings):
        filled["finish"] = assumed_finish({**filled, **pcb_d}, p)
    if "min_hole_mm" in pcb_d:
        filled.pop("min_via", None)
    if "size" in filled and ("width_mm" in pcb_d or "height_mm" in pcb_d):
        w, h = filled.pop("size").split("x")
        for k, v in (("width_mm", w), ("height_mm", h)):
            if k not in pcb_d:
                filled[k] = float(v)
    notes = [f"detected from {', '.join(path.name for path in paths)}: " + ", ".join(f"{k}={v}" for k, v in filled.items())]
    defaults = [f.key for f in rep.findings if f.source == "default" and f.key in filled]
    if defaults:
        notes.append("Assumed defaults (absent from files): " + ", ".join(defaults))
    if "min_via" in filled and float(filled["min_via"]) < .3:
        notes.append("Pricing the detected via tier. A quote left at the form default may omit this surcharge.")
    notes += colors + rep.warnings
    return {**filled, **pcb_d}, notes, unsold


def _add_rails(pcb: PcbSpec, notes: list[str]) -> PcbSpec:
    """"Edge Rails/Fiducials: Added by JLCPCB", as the script of JLC's form (2026-12-24) sizes the board."""
    if pcb.panel == "jlc":
        if pcb.rails == "none":
            return replace(pcb, rails="y" if pcb.array_w_mm >= pcb.array_h_mm else "x")
        notes.append(f"edge_rails ignored: the panel already has rails ({pcb.rails})")
        return pcb
    w, h = pcb.width_mm, pcb.height_mm
    if min(w, h) < 70:       # both sides are brought to 70 mm, by at least 5 mm at each edge
        w, h = (d if d >= 70 else d + 2 * max(5, math.ceil((70 - d) / 2)) for d in (w, h))
    elif h <= w:
        h += 10
    else:
        w += 10
    return replace(pcb, width_mm=round(w, 4), height_mm=round(h, 4))


def _job_quotes(job: dict, job_dir: Path, p: dict, qty: int | None, db: PartDB | None = None, *, cache=None, unsold=None):
    """unsold: what `replace_unsold` said about the options, if they weren't detected here"""
    # Cache only for one invocation, so edited production files take effect on the next quote.
    if cache is None:
        cache = {}
    if unknown := set(job) - {"pcb", "pcba"}:
        raise ValueError(f"unknown job keys: {sorted(unknown)} (a job has the sections [pcb], [pcba] and [[print]])")
    if not any(job.values()):
        raise ValueError("the job is empty: it needs a [pcb] or [[print]] section")
    pcb_d = dict(job.get("pcb", {}))
    a_d = dict(job.get("pcba", {}))
    design = a_d.get("design") or pcb_d.get("design")
    gerbers = a_d.get("gerbers") or pcb_d.get("gerbers")
    panel_auto = not ("panel_x" in pcb_d or "panel_y" in pcb_d)
    pcb_d, detect_notes, detected = _detected_pcb(pcb_d, a_d, job_dir, p, cache)
    if a_d.get("bom") and panel_auto and pcb_d.get("panel") == "customer" and pcb_d.get("panel_x", 1) > 1:
        detect_notes.append("Assuming the BOM and CPL cover the full customer panel. Quantity counts panels. "
                            "For a single-board BOM set pcb.panel_x and pcb.panel_y.")
        pcb_d.update(panel_x=1, panel_y=1)
    if a_d:
        pcb_d.setdefault("flying_probe", True)    # the assembly flow orders the board e-tested
        pcb_d.setdefault("auto_confirm_file", False)
    edge_rails = a_d.pop("edge_rails", None)
    per_panel = PcbSpec.from_dict(pcb_d).boards_per_panel
    if "qty" in a_d:
        PcbaSpec.from_dict({"qty": a_d["qty"]})       # it is reckoned with below
    if a_d.get("tier", "economic") not in ("auto", "economic", "standard"):
        raise ValueError("assembly tier must be auto, economic or standard")
    if qty is None and a_d.get("qty") and "qty" not in pcb_d:
        pcb_d["qty"] = _min_pcb_qty(math.ceil(a_d["qty"] / per_panel), p)
    if qty is not None:   # qty = boards; the PCB order is in panels when panelized
        pcb_d["qty"] = _min_pcb_qty(math.ceil(qty / per_panel), p) if a_d else qty
        if a_d:
            own = a_d.get("qty") or job.get("pcb", {}).get("qty", 0) * per_panel
            if not a_d.get("bom") and a_d.get("parts_cost") and own:    # given for the job's own quantity
                a_d["parts_cost"] *= qty / own
            a_d["qty"] = qty
    pcb = PcbSpec.from_dict(pcb_d)
    aq = None
    stats = None
    if a_d:
        bom_path = a_d.pop("bom", None)
        cpl_path = a_d.pop("cpl", None)
        joints_override = a_d.pop("joints", None)      # [pcba.joints] C356849 = 43
        a_d.pop("gerbers", None)
        a_d.pop("design", None)
        a_d.setdefault("qty", pcb.qty * pcb.boards_per_panel)
        if a_d["qty"] > pcb.qty * pcb.boards_per_panel:
            raise ValueError("Assembly quantity exceeds the number of boards ordered")
        refusal = lambda: economic_refusal(PcbaSpec.from_dict(pcba_defaults_from_pcb(a_d, pcb)), p)
        auto = a_d.get("tier", "auto") == "auto"
        refused = refusal()
        if auto:
            a_d["tier"] = "standard" if refused else "economic"
        if bom_path:
            def source(value):
                if isinstance(value, list):
                    value = next((v for v in value if not v.endswith(".gbrjob")), None)
                return job_dir / value if value else None

            gerber_path = source(gerbers)
            pad_key = ("pads", source(design), gerber_path)
            if pcb.panel == "customer" and pcb.boards_per_panel > 1:      # JLC's own panel: the gerbers hold one board
                pitch = min(size / n for size, n in ((pcb.unit_w_mm, pcb.panel_x), (pcb.unit_h_mm, pcb.panel_y)) if n > 1)
                pad_key += (pcb.boards_per_panel, pitch / 2)
            if pad_key not in cache:
                cache[pad_key] = _pads(*pad_key[1:])
            pads = cache[pad_key]

            def analyze(tier):
                key = ("bom", bom_path, cpl_path, pad_key, a_d["qty"], tier, str(joints_override))
                if key not in cache:
                    cache[key] = B.analyze(job_dir / bom_path, a_d["qty"], p, db,
                                 job_dir / cpl_path if cpl_path else None, tier,
                                 joints_override, pads, gerber_path, geometry_cache=cache.setdefault("geometry", {}))
                return cache[key]

            stats = analyze(a_d["tier"])
            a_d = {"sides": stats.sides, "standard_only": stats.standard_only, **a_d}
            refused = refused or refusal()
            if auto and a_d["tier"] == "economic" and refused:
                a_d["tier"] = "standard"
                stats = analyze("standard")
            for k in ("smt_joints", "extra_smt_joints", "tht_joints", "extra_tht_joints", "unique_basic", "unique_extended",
                      "unique_preferred", "parts_cost", "xray_components", "stencil_sides"):
                a_d.setdefault(k, getattr(stats, k))
        if auto:
            detect_notes.append(f"Assumed {a_d['tier']} assembly{f' ({refused})' if refused else ''}. "
                                "Set pcba.tier to override.")
        if edge_rails and a_d["tier"] == "standard":
            pcb = _add_rails(pcb, detect_notes)
        elif edge_rails:
            detect_notes.append("edge_rails ignored: Economic assembly needs none")
        spec = PcbaSpec.from_dict(pcba_defaults_from_pcb(a_d, pcb))
        aq = quote_pcba(spec, p)
        aq.incomplete = bool(stats and stats.incomplete)
        bare = pcb.panel == "none" or (pcb.panel == "jlc" and pcb.rails == "none")
        if spec.tier == "standard" and bare and edge_rails is None:
            aq.warnings.append("Standard assembly needs edge rails and fiducials. If the board has none, JLC adds them "
                               "and bills the larger board: set pcba.edge_rails = true (false hides this note).")
    pq = quote_pcb(pcb, p)
    pq.warnings[:0] = detect_notes
    for key, why in (unsold or detected).items():
        if key != "inner_copper_oz" or pcb.layers >= 4:
            pq.refuse(why, key)
    return pcb, pq, aq, stats


def pcb_title(s: PcbSpec) -> str:
    if s.panel == "customer" and s.boards_per_panel == 1:
        return f"PCB {s.layers}L {s.qty} customer panels ({s.unit_w_mm:g}x{s.unit_h_mm:g}mm)"
    if s.panel == "none":
        return f"PCB {s.layers}L {s.width_mm:g}x{s.height_mm:g}mm x{s.qty}"
    return (f"PCB {s.layers}L {s.qty} panels of {s.panel_x}x{s.panel_y} "
            f"({s.unit_w_mm:g}x{s.unit_h_mm:g}mm, {s.qty * s.boards_per_panel} boards)")


def measure(name: str, data: bytes, step_meshes: list[int] | None = None) -> dict:
    """A model file as the fields of a [[print]] section, `problems` being what is wrong with the mesh. JLC3DP measures in
    0.001 cm as well."""
    s = read_shape(name, data, step_meshes)
    return dict(name=name, volume_cm3=s.volume_cm3, area_cm2=s.area_cm2, size="x".join(f"{round(v, 2):g}" for v in s.size_mm),
                bodies=s.bodies, problems=s.problems)


def quote_order(job: dict, folder: Path, p: dict, qty: int | None, db: PartDB | None = None, *, cache=None) -> list[Item]:
    """Price every section of a job. `qty` is the number of boards (of panels, if they aren't assembled) or, in an order
    without any, of each printed part."""
    cache = {} if cache is None else cache
    if qty is not None and qty <= 0:
        raise ValueError("quantity must be positive")
    parts = job.get("print", [])
    if not isinstance(parts, list) or not all(isinstance(part, dict) for part in parts):
        raise ValueError("write [[print]] with double brackets, once for each printed part, and its options below")
    items, boards, unit = [], None, ""
    if set(job) != {"print"}:
        pcb, pq, aq, stats = _job_quotes({k: v for k, v in job.items() if k != "print"}, folder, p, qty, db, cache=cache)
        unit = "panel" if pcb.panel == "customer" and pcb.boards_per_panel == 1 else "board"
        boards = pcb.qty * pcb.boards_per_panel
        items.append(Item("pcb", pcb_title(pcb), boards, unit, pq))
        if aq:
            boards = qty or job["pcba"].get("qty") or boards
            items.append(Item("assembly", f"Assembly ({aq.tier}) x{boards}", boards, unit, aq, stats))
    several_inserts = sum(bool(part.get("inserts")) for part in parts) > 1
    for part in parts:
        part = {"other_inserts": several_inserts, **part}
        if file := part.pop("file", None):       # keys set in the job win over what the file measures
            if not isinstance(file, str):
                raise ValueError(f"file names one model, not {file!r}. Write a [[print]] section for each")
            path = folder / file
            if path not in cache:
                cache[path] = measure(path.name, path.read_bytes())
            part = {**cache[path], **part}
        name, problems, per_board = part.pop("name", ""), part.pop("problems", []), part.pop("per_board", None)
        if per_board is not None:
            if boards is None or "qty" in part:
                raise ValueError("per_board needs a [pcb] section in the same job, and no qty")
            if unit == "panel":
                raise ValueError("per_board: this order counts your own panels, not the boards on them. Set qty for the printed part")
            part["qty"] = per_board * boards
        elif boards is None and qty is not None:
            part["qty"] = qty
        spec = PrintSpec.from_dict(part)
        q = quote_print(spec, p)
        q.warnings[:0] = problems
        items.append(Item("print", f"{q.title}{f': {name}' if name else ''}", spec.qty, "piece", q, spec=spec))
    return items


def order_json(qty: int | None, items: list[Item], to: str | None, p: dict, compare_prints: bool = False) -> dict:
    """One order for programs. `total` is null when something in it has no price or can't be ordered that way."""
    prices = [i.quote.price for i in items]
    complete = None not in prices
    out = dict(qty=qty, total=round(sum(prices), 2) if complete else None, complete=complete, items=[])
    for i in items:
        row = dict(kind=i.kind, title=i.title, qty=i.qty, unit=i.unit, total=i.quote.price,
                   lines=[asdict(l) for l in i.quote.lines], warnings=list(dict.fromkeys(i.quote.warnings)),
                   refused=list(i.quote.refused.values()))
        if i.kind == "assembly":
            row["tier"] = i.quote.tier
        if i.kind == "print":
            row.update(material=i.quote.material, color=i.quote.color, finish=i.quote.finish, build_hours=i.quote.hours, kg=i.quote.kg)
            row["spec"] = {k: v for k, v in asdict(i.spec).items() if k not in row}
            if compare_prints:
                row["materials"] = compare(i.spec, p)
        if i.bom:
            row.update(parts=[asdict(l) for l in i.bom.lines], warnings=row["warnings"] + i.bom.warnings)
        out["items"].append(row)
    printed = [i.quote for i in items if i.kind == "print"]
    if printed:
        out.update(print_prices_read=p["printing"]["read"], print_build_hours=max(q.hours for q in printed))
        if to and not any(q.refused for q in printed):
            out["print_delivery"] = delivery(printed, to, p)
    return out
