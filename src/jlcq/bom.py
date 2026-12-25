"""BOM CSV -> assembly stats (joints, unique part counts, parts cost with attrition).

Two BOM formats are accepted (header names are case-insensitive, separators and encodings are
listed in placements.read_rows):

1. JLC's format: `Comment, Designator, Footprint, LCSC Part #`. Qty = number of designators.
   Exports with the names in LCSC_COLS, REF_COLS and QTY_COLS (KiCad, EasyEDA) work too.
2. jlcq's format, where every column except qty (or designator) is optional:
     part        LCSC number (C25804) or any id; rows with the same part are merged
     qty         placements per board (or a `designator` column to count)
     type        basic | extended | preferred
     joints      solder joints per placement
     mount       smt | tht
     side        top | bottom
     unit_price  price per piece, or price breaks "1:0.012;100:0.008;1000:0.005"
     moq         minimum purchase quantity
     extra       fixed extra pieces bought (overrides the attrition rule)
     xray        1 if the part needs X-ray (default: JLC's own X-ray flag, Standard only)
     dnp         1 leaves the row out

Any blank column is filled from LCSC/JLC data when the part is an LCSC number
(see parts.py). Explicit BOM values always win.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from pathlib import Path

from .parts import PartDB, day, guess_joints
from .placements import board_side, infer_pads, read_cpl, read_rows

LCSC_COLS = ("lcsc", "lcsc part #", "lcsc part", "lcsc part number", "jlcpcb part #", "jlcpcb part", "jlc part #",
             "supplier part", "part")
REF_COLS = ("designator", "designators", "reference", "references", "reference(s)", "ref", "refs")
QTY_COLS = ("qty", "quantity")
YES = ("1", "yes", "y", "true", "x")
MOUNTS = {"smt": "smt", "smd": "smt", "surface mount": "smt", "tht": "tht", "th": "tht", "through hole": "tht",
          "thru hole": "tht", "plugin": "tht"}


@dataclass
class BomLine:
    part: str
    desc: str
    type: str
    mount: str
    per_board: int
    joints: int
    buy: int
    unit: float
    cost: float
    price_from: str          # bom | lcsc | jlc | none
    joints_from: str = ""
    refs: list[str] = field(default_factory=list)
    in_library: bool | None = None  # False: JLC may refuse to assemble it. None: not looked up


@dataclass
class BomStats:
    smt_joints: int = 0
    extra_smt_joints: int = 0     # whole order: joints of SMT attrition parts
    extra_tht_joints: int = 0     # whole order: joints of spare THT parts
    tht_joints: int = 0
    unique_basic: int = 0
    unique_extended: int = 0
    unique_preferred: int = 0
    parts_cost: float = 0.0
    xray_components: int = 0
    sides: int = 1
    tier: str = "economic"
    standard_only: bool = False
    stencil_sides: int = 1          # sides with SMT parts (THT-only sides need no stencil)
    lines: list[BomLine] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def incomplete(self) -> bool:
        return any(line.price_from == "none" for line in self.lines)

    @property
    def not_in_library(self) -> list[str]:
        return [line.part for line in self.lines if line.in_library is False]


def unit_price(spec: str, n: int) -> float:
    spec = (spec or "0").replace("$", "").strip()
    if ":" not in spec:
        return float(spec)
    breaks = sorted((int(q), float(p)) for q, p in (c.split(":") for c in spec.split(";") if c.strip()))
    price = breaks[0][1]
    for q, p in breaks:
        if n >= q:
            price = p
    return price


def _value(part: str, r: dict, column: str, convert=lambda s: int(float(s))):
    """A number from the BOM, or an error that names its part and column."""
    try:
        return convert(r[column])
    except (ValueError, OverflowError):
        raise ValueError(f"{part}: invalid {column} {r[column]!r}") from None


def _first(r: dict, columns) -> str:
    return next((r[c] for c in columns if r.get(c)), "")


def _code(s: str) -> str:
    return s.upper() if re.fullmatch(r"[cC]\d+", s) else s


def _library_type(s: str) -> str:
    """'Extended Part' -> 'extended'; '' for text that is no JLC library type."""
    m = re.match(r"(basic|base$)|(extended|expand)|(preferred)", s.lower())
    return ("basic", "extended", "preferred")[m.lastindex - 1] if m else ""


def _mount(s: str) -> str:
    return MOUNTS.get(re.sub(r"[\s_-]+", " ", s.lower()), "")


def _designators(s: str) -> list[str]:
    refs = []
    for d in re.split(r"[\s,;]+", s or ""):
        m = re.fullmatch(r"([A-Za-z_]+)(\d+)-\1(\d+)", d)      # KiCad writes R1-R4 for four parts
        if m and int(m[2]) < int(m[3]):
            refs += [m[1] + str(n).zfill(len(m[2])) for n in range(int(m[2]), int(m[3]) + 1)]
        elif d:
            refs.append(d)
    return refs


def read_bom(raw: bytes) -> list[dict[str, str]]:
    return read_rows(raw, {*LCSC_COLS, *REF_COLS, *QTY_COLS}, "BOM")


def _group_rows(rows, warnings=None):
    """Pool purchases across designators before applying loss, minimums and breaks."""
    groups = {}
    seen = set()
    warnings = [] if warnings is None else warnings
    unknown = {}
    for i, r in enumerate(rows):
        r = dict(r)
        dnp = r.get("dnp", "").lower()
        if dnp in (*YES, "dnp", "dnf", "dni") or dnp.startswith("do not"):
            continue
        code = _code(_first(r, LCSC_COLS))
        part = code or r.get("comment") or r.get("value") or f"row{i + 1}"
        if dnp not in ("", "0", "no", "n", "false"):
            warnings.append(f"{part}: DNP value '{r['dnp']}' not understood, so the part is placed. Use yes or no.")
        for column, convert in (("type", _library_type), ("mount", _mount)):
            if text := r.get(column):
                r[column] = convert(text)
                if not r[column]:
                    unknown.setdefault(column, {})[text] = True
        refs = _designators(_first(r, REF_COLS))
        raw = _first(r, QTY_COLS)
        try:
            qty = float(raw or len(refs))
        except ValueError:
            qty = -1
        if qty < 0 or not qty.is_integer():
            raise ValueError(f"{part}: invalid quantity {raw}")
        qty = int(qty)
        if not qty:
            if not refs and not raw:
                raise ValueError(f"{part}: missing qty or designators")
            continue
        if refs and len(refs) != qty:
            raise ValueError(f"{part}: quantity {qty} differs from {len(refs)} designators")
        for ref in refs:
            if ref in seen:
                raise ValueError(f"duplicate BOM designator {ref}")
            seen.add(ref)
        key = code or i
        if key not in groups:
            groups[key] = (code, part, dict(r, _indices=[]), [], set())
        _, _, first, all_refs, sides = groups[key]
        first["_indices"].append(i)
        for field in ("type", "joints", "mount", "unit_price", "moq", "extra", "xray"):
            if r.get(field) and first.get(field) and r[field] != first[field]:
                raise ValueError(f"{part}: conflicting {field} in BOM")
            if r.get(field):
                first[field] = r[field]
        side = board_side(r.get("side", ""))
        all_refs.extend((ref, side) for ref in refs)
        if not refs:
            sides.add(side)
        first["_qty"] = first.get("_qty", 0) + qty
    for column, texts in unknown.items():
        use = "basic, extended or preferred" if column == "type" else "smt or tht"
        shown = [*texts][:3] + ["..."] * (len(texts) > 3)
        warnings.append(f"BOM column {column}: ignored {', '.join(shown)}, using part data. Values are {use}.")
    if not groups:
        raise ValueError("BOM has no populated parts")
    return groups.values()


def _attrition_rule(att: dict, tier: str, kind: str, mount: str, package: str) -> dict:
    """Rule {pct, min_extra} for one BOM row. Old flat params (basic_pct ...) still work."""
    if "basic_pct" in att:   # legacy single-tier form
        k = "basic" if kind == "basic" else "extended"
        return {"pct": att[f"{k}_pct"], "min_extra": att[f"{k}_min_extra"]}
    t = att.get(tier) or att.get("economic") or {}
    if mount == "tht":
        return t.get("tht", {"pct": 0.0, "min_extra": 0})
    if kind == "basic":
        for pkg, rule in t.get("by_package", {}).items():
            if package and package.lower().startswith(pkg.lower()):
                return rule
        return t.get("basic", {"pct": 0.0, "min_extra": 0})
    return t.get("extended", {"pct": 0.0, "min_extra": 0})


def analyze(path: str | Path, boards: int, params: dict, db: PartDB | None = None,
            cpl: str | Path | None = None, tier: str = "economic",
            joints_override: dict[str, int] | None = None,
            pads_by_ref: dict[str, int] | None = None, gerbers=None, *, geometry_cache=None) -> BomStats:
    att = params["pcba"]["attrition"]
    pcfg = params["pcba"].get("parts", {})
    source = pcfg.get("price_source", "lcsc")
    st = BomStats(tier=tier)
    placements = read_cpl(cpl)
    pads_by_ref = pads_by_ref or {}
    inferred = {}
    if gerbers and placements and not placements.keys() <= pads_by_ref.keys():
        key = (gerbers, cpl)
        if geometry_cache is None:
            inferred = infer_pads(gerbers, placements)
        else:
            if key not in geometry_cache:
                geometry_cache[key] = infer_pads(gerbers, placements)
            inferred = geometry_cache[key]
    if gerbers and not pads_by_ref and not inferred:
        st.warnings.append("No matching Gerber pad labels or isolated CPL patterns. Check CPL origin and units." if cpl else
                           "The Gerbers don't name their pads. Joints are counted there only with a CPL.")
    if not cpl and gerbers:
        st.warnings.append("No CPL supplied. Using BOM sides or assuming top.")
    seen: set = set()
    sides: set[str] = set()
    smt_sides: set[str] = set()
    expired: dict[str, float] = {}
    rows = read_bom(Path(path).read_bytes())
    if not rows:
        raise ValueError("empty BOM")
    groups = _group_rows(rows, st.warnings)
    joints_override = {_code(k): v for k, v in (joints_override or {}).items()}
    if unused := joints_override.keys() - {part for _, part, *_ in groups}:
        st.warnings.append(f"[pcba.joints] ignored {', '.join(sorted(unused))}: not a part placed from the BOM")
    for code, part, r, entries, part_sides in groups:
        qty = r["_qty"]
        refs = [ref for ref, _ in entries]
        for ref in refs:
            if ref in placements and placements[ref].repeated:
                raise ValueError(f"{cpl}: duplicate CPL designator {ref}")
        missing = [ref for ref in refs if ref not in placements]
        if cpl and missing:
            st.warnings.append(f"{part}: missing from CPL: {', '.join(missing)} (still counted)")
        elif cpl and not refs:
            st.warnings.append(f"{part}: no designators in the BOM, so its side is not read from the CPL. Add them "
                               "in a Designator column.")
        part_sides.update(placements[ref].side if ref in placements else side for ref, side in entries)
        info = db.get(code) if (db and code) else None
        if info and info.errors:
            errs = [e for e in info.errors if not (info.jlc_detail and e.startswith("LCSC: not found"))
                    and not e.startswith("JLC library: not found")]
            if errs:
                st.warnings.append(f"{code}: " + "; ".join(errs))
        if info and not info.in_library:
            st.warnings.append(f"{code}: not in JLC's assembly library according to jlcsearch, so JLC may refuse to "
                               "place it even if its parts page shows stock. Check it on the order form or replace it.")
        if info and db.expired(info):
            expired[code] = info.fetched_at

        kind = (r.get("type") or (info.type if info else "") or "").lower()
        if not kind:
            kind = "extended"
            st.warnings.append(f"{part}: unknown library type, assumed extended")
        package = (info.package if info else "") or r.get("footprint", "")
        joints, guessed = info.joints() if info and (info.package or info.pins or info.description) else guess_joints(package)
        origin = "guess" if guessed else "library" if info and info.pins else "package"
        measured = pcfg.get("billed_joints", {}).get(code)
        placed = None
        if r.get("joints"):
            joints, origin = _value(part, r, "joints"), "BOM"
        elif part in joints_override:
            joints, origin = int(joints_override[part]), "job"
        elif measured is not None:
            joints, origin = int(measured), "JLC"
        elif refs:
            exact = [pads_by_ref[d] for d in refs if d in pads_by_ref]
            geometry = [inferred[d] for d in refs if d in inferred and d not in pads_by_ref]
            if exact:
                joints, origin = max(sorted(set(exact)), key=exact.count), "file"
                placed = sum(exact) + (qty - len(exact)) * joints
                if len(set(exact)) > 1 or len(exact) != qty:
                    st.warnings.append(f"{part}: counted {len(exact)}/{qty} placements, using {joints} for spares and missing refs")
            elif (guessed and len(geometry) == qty and len(set(geometry)) == 1
                  and (joints == 2 or geometry[0] >= joints)):
                joints, origin = geometry[0], "geometry"
        if origin == "guess":
            st.warnings.append(f"{part}: guessed {joints} joints from package '{package}'")
        if placed is None:
            placed = qty * joints
        mount = r.get("mount") or ("tht" if info and info.tht else "smt")

        sides |= part_sides
        if mount != "tht":
            smt_sides |= part_sides
        if mount == "tht":
            st.tht_joints += placed
        else:
            st.smt_joints += placed
        xray = r.get("xray", "").lower()
        if xray in YES or (not xray and info and info.xray and tier == "standard"):
            st.xray_components += qty
        if info and info.std_only:
            st.standard_only = True
        if info and info.std_only and tier == "economic":
            st.warnings.append(f"{part}: JLC lists it as Standard-assembly only; Economic won't place it "
                               f"(use pcba.tier=standard)")
        unique = code or (part, r.get("footprint"))     # 100nF 0402 and 100nF 0805 are two parts
        if unique not in seen and mount == "smt":
            seen.add(unique)
            if kind == "extended":
                st.unique_extended += 1
            elif kind == "preferred":
                st.unique_preferred += 1
            else:
                st.unique_basic += 1

        need = qty * boards
        least = 1
        if r.get("extra"):
            extra = _value(part, r, "extra")
        else:
            rule = _attrition_rule(att, tier, kind, mount, package)
            if "basic_pct" in att:
                extra = math.ceil(need * rule["pct"]) + rule["min_extra"]
            else:
                # big orders: a share of the pieces, rounded down [measured on C25804 (0603) and C1525 (0402)]
                share = math.floor(round(need * rule["pct"], 6)) if need > rule.get("pct_above", 0) else 0
                if rule.get("jlc_loss") and info and info.jlc_detail:
                    # JLC's own per-part numbers: spares = lossNumber exactly (0 means none, even
                    # for basic parts [measured]), then at least leastNumber
                    # attrition is per side: a part placed on both sides gets lossNumber twice [measured]
                    extra = (info.jlc_loss or 0) * len(part_sides)
                    if extra:
                        extra = max(extra, share)
                    least = info.jlc_least or 1
                else:
                    extra = max(rule["min_extra"], share)
        moq = _value(part, r, "moq") if r.get("moq") else (info.moq if info and pcfg.get("apply_lcsc_moq") else 1)
        buy = max(need + extra, moq, least)
        if info and info.jlc_detail and info.jlc_stock is not None and info.jlc_stock < buy:
            st.warnings.append(f"{part}: JLC stock {info.jlc_stock} < {buy} needed including spares "
                               "(still counted in this estimate)")
        if mount == "tht":     # JLC bills the joints of every part it buys, spares included
            st.extra_tht_joints += (buy - need) * joints
        else:
            st.extra_smt_joints += (buy - need) * joints

        if r.get("unit_price"):
            unit, frm = _value(part, r, "unit_price", lambda s: unit_price(s, buy)), "bom"
        elif info and info.price(buy, source) is not None:
            unit = info.price(buy, source)
            frm = "jlc" if (source == "jlc" and info.jlc_price is not None) or not info.ladder else "lcsc"
        else:
            unit, frm = 0.0, "none"
            if info:
                st.warnings.append(f"{part}: no price found (add unit_price)")
            elif re.fullmatch(r"C\d+", code):
                st.warnings.append(f"{part}: no cached part data. Look it up online with 'jlcq parts {part}' "
                                   "or add unit_price")
            else:
                st.warnings.append(f"{part}: no price (add unit_price or an LCSC number)")
        cost = buy * unit
        st.parts_cost += cost
        desc = (info.description if info else "") or r.get("comment", "")
        st.lines.append(BomLine(part, desc, kind, mount, qty, joints, buy, unit, cost, frm, origin, refs,
                                in_library=info.in_library if info else None))

    if expired:
        st.warnings.append(f"Cached part data older than {db.ttl / 86400:g} days (oldest {day(min(expired.values()))}). "
                           f"Prices and stock may have changed. Update it online with 'jlcq parts {' '.join(expired)}'")
    st.sides = 2 if {"top", "bottom"} <= sides else 1
    st.stencil_sides = 2 if {"top", "bottom"} <= smt_sides else 1
    st.parts_cost = round(st.parts_cost, 4)
    return st
