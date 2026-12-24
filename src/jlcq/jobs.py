"""Shared production-file to quote pipeline for CLI and browser."""
from __future__ import annotations

import math
from dataclasses import replace
from pathlib import Path

from . import bom as B
from .model import PcbaSpec, PcbSpec, assumed_finish, economic_refusal, pcba_defaults_from_pcb, quote_pcb, quote_pcba
from .parts import PartDB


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


def _detected_pcb(pcb_d: dict, a_d: dict, job_dir: Path, p: dict, cache) -> tuple[dict, list[str]]:
    """Fill [pcb] keys the job doesn't set from pcb.design / pcb.gerbers (or the pcba ones).
    Keys set in the job win."""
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
        return pcb_d, []
    paths = tuple(job_dir / s for s in srcs)
    if paths not in cache:
        cache[paths] = _detect_files(paths)
    rep = cache[paths]
    found = pcb_fields(rep)
    if "size" not in found and "size" not in pcb_d and not {"width_mm", "height_mm"} <= pcb_d.keys():
        raise ValueError("No board dimensions detected. Set pcb.size or include the outline.")
    other = []
    for key in ("color", "silk_color"):
        default = getattr(PcbSpec, key)
        if key not in pcb_d and found.get(key, default) not in p["pcb"]["options"][key]:
            other.append(f"JLC has no {key.replace('_', ' ')} {found[key]}. Assuming {default}. Set pcb.{key} to the one you "
                         "will order.")
            found[key] = default
    if a_d.get("bom") and any(f.key == "finish" and f.source == "default" for f in rep.findings):
        found["finish"] = assumed_finish({**found, **pcb_d}, p)
    filled = {k: v for k, v in found.items() if k not in pcb_d}
    if "min_hole_mm" in pcb_d:
        filled.pop("min_via", None)
    if "size" in filled and ("width_mm" in pcb_d or "height_mm" in pcb_d):
        w, h = filled.pop("size").split("x")
        for k, v in (("width_mm", w), ("height_mm", h)):
            if k not in pcb_d:
                filled[k] = float(v)
    notes = [f"detected from {', '.join(srcs)}: " + ", ".join(f"{k}={v}" for k, v in filled.items())]
    defaults = [f.key for f in rep.findings if f.source == "default" and f.key in filled]
    if defaults:
        notes.append("Assumed defaults (absent from files): " + ", ".join(defaults))
    if "min_via" in filled and float(filled["min_via"]) < .3:
        notes.append("Pricing the detected via tier. A quote left at the form default may omit this surcharge.")
    notes += other + rep.warnings
    return {**filled, **pcb_d}, notes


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


def _job_quotes(job: dict, job_dir: Path, p: dict, qty: int | None, db: PartDB | None = None, *, cache=None):
    # Cache only for one invocation, so edited production files take effect on the next quote.
    if cache is None:
        cache = {}
    if qty is not None and qty <= 0:
        raise ValueError("quantity must be positive")
    if unknown := set(job) - {"pcb", "pcba"}:
        raise ValueError(f"unknown job keys: {sorted(unknown)} (a job has the sections [pcb] and [pcba])")
    if not any(job.values()):
        raise ValueError("the job is empty: it needs a [pcb] section")
    pcb_d = dict(job.get("pcb", {}))
    a_d = dict(job.get("pcba", {}))
    design = a_d.get("design") or pcb_d.get("design")
    gerbers = a_d.get("gerbers") or pcb_d.get("gerbers")
    panel_auto = not ("panel_x" in pcb_d or "panel_y" in pcb_d)
    pcb_d, detect_notes = _detected_pcb(pcb_d, a_d, job_dir, p, cache)
    if a_d.get("bom") and panel_auto and pcb_d.get("panel") == "customer" and pcb_d.get("panel_x", 1) > 1:
        detect_notes.append("Assuming the BOM and CPL cover the full customer panel. Quantity counts panels. "
                            "For a single-board BOM set pcb.panel_x and pcb.panel_y.")
        pcb_d.update(panel_x=1, panel_y=1)
    if a_d:
        pcb_d.setdefault("flying_probe", True)    # the assembly flow orders the board e-tested
        pcb_d.setdefault("auto_confirm_file", False)
    edge_rails = a_d.pop("edge_rails", None)
    per_panel = PcbSpec.from_dict({**pcb_d, "qty": 1}).boards_per_panel
    if per_panel < 1 or pcb_d.get("qty", 1) <= 0 or a_d.get("qty", 1) <= 0:
        raise ValueError("order and panel quantities must be positive")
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
        bare = pcb.panel == "none" or (pcb.panel == "jlc" and pcb.rails == "none")
        if spec.tier == "standard" and bare and edge_rails is None:
            aq.warnings.append("Standard assembly needs edge rails and fiducials. If the board has none, JLC adds them "
                               "and bills the larger board: set pcba.edge_rails = true (false hides this note).")
    pq = quote_pcb(pcb, p)
    pq.warnings[:0] = detect_notes
    return pcb, pq, aq, stats
