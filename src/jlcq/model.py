"""The cost model. Pure functions of (spec, params) -> Quote."""

from __future__ import annotations

import math
from dataclasses import dataclass, field, fields
from difflib import get_close_matches
from typing import Any


@dataclass
class Line:
    key: str
    label: str
    amount: float
    note: str = ""


@dataclass
class Quote:
    lines: list[Line] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    tier: str = ""       # assembly quotes: "economic" or "standard"
    refused: dict[str, str] = field(default_factory=dict)    # the warnings about what JLC doesn't offer
    incomplete: bool = False     # a part on the BOM has no price

    @property
    def price(self) -> float | None:
        """The total, unless something is missing in it or JLC doesn't offer what was asked."""
        return None if self.incomplete or self.refused else self.total

    def refuse(self, why: str, key: str = "") -> None:
        self.refused[key or why] = why
        self.warnings.append(why)

    def add(self, key: str, label: str, amount: float, note: str = "") -> None:
        if amount:
            self.lines.append(Line(key, label, round(amount, 4), note))

    @property
    def total(self) -> float:
        return _round_cents(sum(l.amount for l in self.lines))   # half a cent goes up, as on JLC's page

    def items(self) -> dict[str, float]:
        out: dict[str, float] = {}
        for l in self.lines:
            out[l.key] = out.get(l.key, 0.0) + l.amount
        out["total"] = self.total
        return out


def _from_dict(cls, data: dict[str, Any]):
    types = {f.name: f.type for f in fields(cls)}
    if unknown := sorted(set(data) - types.keys()):
        raise ValueError("unknown option " + ", ".join(
            name + "".join(f" (did you mean {near}?)" for near in get_close_matches(name, types, 1)) for name in unknown))
    for name, v in data.items():
        if types[name] in ("int", "float"):
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                raise ValueError(f"{name} must be a number, not {v!r}")
            if not 0 <= v < math.inf:
                raise ValueError(f"{name} can't be negative or infinite, like {v!r}")
        if types[name] == "str" and not isinstance(v, str):
            raise ValueError(f"{name} must be text, not {v!r}")
    return cls(**data)


# ---------------------------------------------------------------------------
# Bare PCB
# ---------------------------------------------------------------------------

@dataclass
class PcbSpec:
    layers: int = 2
    width_mm: float = 100.0
    height_mm: float = 100.0
    qty: int = 5
    thickness: float = 1.6
    color: str = "green"
    finish: str = "hasl_leaded"
    outer_copper_oz: float = 1
    via_covering: str = "tented"
    min_hole_mm: float = 0.3
    min_trace_mm: float = 0.127
    castellated: bool = False
    gold_fingers: bool = False
    impedance: bool = False
    remove_order_number: bool = False
    confirm_production_file: bool = False
    # The rest of JLC's PCB form (params: pcb.options.<name>). Defaults are JLC's.
    silk_color: str = "white"
    inner_copper_oz: float = 0.5           # 4L+
    min_via: str | None = None             # "0.3" .. "0.1" (hole; "0.2/0.3" also accepted); None: from min_hole_mm
    material: str = "tg135"                # tg135 | tg140 | tg150 | tg155 | tg170
    brand: str = "any"                     # any | kb | shengyi | nanya
    via_plating: str = "default"           # default | conductive_adhesive | horizontal
    impedance_tolerance: int = 20          # 20 | 10 (%)
    appearance: str = "standard"           # standard | superb
    silkscreen_tech: str = "standard"      # standard | high_precision | multicolor | high_definition
    package_box: str = "jlc"               # jlc | blank
    inspection_report: str | list = "none" # none | final | electrical | reliability | microsection | rohs | ionic | nickel_corrosion | sem
    outline_tolerance: float = 0.2         # 0.2 | 0.1 mm
    product_type: str = "industrial"       # industrial | aerospace | medical
    countersink: int | str | None = None   # None | 90 | 135 (degrees)
    gold_fingers_bevel: bool = False
    blind_slots: bool = False
    edge_plating: bool = False
    press_fit: bool = False
    backdrill: bool = False
    kelvin_test: bool = False              # 4-wire Kelvin test
    impedance_report: bool = False
    paper_between: bool = False
    no_xout: bool = False                  # "X-out board: Not Accept"
    humidity_card: bool = False
    ul_marking: bool = False
    barcode_2d: bool = False
    base_material: str = "fr4"             # anything else: JLC quotes it on another form
    via_in_pad: int = 0                    # informational (from `jlcq detect`)
    designs: int = 1
    # Panelization. qty counts panels when panelized (as on JLC's form).
    #   none:     single boards.
    #   jlc:      "Panel by JLCPCB": width/height are ONE board; JLC builds a panel_x x panel_y array
    #             with panel_spacing_mm gaps and rails of rail_mm on the chosen sides.
    #   customer: "Panel by Customer": width/height are the whole panel (your gerber), holding
    #             panel_x x panel_y boards.
    panel: str = "none"
    panel_x: int = 1                # boards along width_mm
    panel_y: int = 1                # boards along height_mm
    panel_spacing_mm: float = 0.0   # the quote page's V-cut panels have no gap [measured]
    rails: str = "none"             # none | x (left+right, adds to width) | y (top+bottom) | both
    rail_mm: float = 5.0
    # Flying-probe e-test. None = JLC's default: on for castellated boards and for boards that
    # go to assembly (the PCBA flow saves it on). Charged only on production-size orders.
    flying_probe: bool | None = None
    # JLC adds "Confirm production file" by itself to big bare-PCB orders, not to assembly ones.
    auto_confirm_file: bool = True

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "PcbSpec":
        d = dict(d)
        if "size" in d:  # "80x60"
            size = d.pop("size")
            try:
                d["width_mm"], d["height_mm"] = (float(v) for v in str(size).lower().split("x"))
            except ValueError:
                raise ValueError(f"size must look like 80x60 (mm), not {size!r}") from None
        s = _from_dict(cls, d)
        s.finish = s.finish.lower()
        for name in ("width_mm", "height_mm", "qty", "panel_x", "panel_y", "designs"):
            if not getattr(s, name) > 0:
                raise ValueError(f"{name} must be positive, not {getattr(s, name)}")
        if s.panel not in ("none", "jlc", "customer"):
            raise ValueError(f"panel must be none | jlc | customer, not {s.panel!r}")
        if s.rails not in ("none", "x", "y", "both"):
            raise ValueError(f"rails must be none | x | y | both, not {s.rails!r}")
        return s

    @property
    def board_area_mm2(self) -> float:
        """Area of what JLC fabricates and prices: one board, or one panel."""
        return self.unit_w_mm * self.unit_h_mm

    @property
    def boards_per_panel(self) -> int:
        return self.panel_x * self.panel_y if self.panel != "none" else 1

    @property
    def array_w_mm(self) -> float:
        if self.panel != "jlc":
            return self.width_mm
        return self.panel_x * self.width_mm + (self.panel_x - 1) * self.panel_spacing_mm

    @property
    def array_h_mm(self) -> float:
        if self.panel != "jlc":
            return self.height_mm
        return self.panel_y * self.height_mm + (self.panel_y - 1) * self.panel_spacing_mm

    @property
    def unit_w_mm(self) -> float:
        rail = self.rail_mm * 2 if self.panel == "jlc" and self.rails in ("x", "both") else 0.0
        return self.array_w_mm + rail

    @property
    def unit_h_mm(self) -> float:
        rail = self.rail_mm * 2 if self.panel == "jlc" and self.rails in ("y", "both") else 0.0
        return self.array_h_mm + rail

    @property
    def single_board_mm2(self) -> float:
        """One board's own area (for assembly packing etc.)."""
        if self.panel == "customer":
            return self.width_mm * self.height_mm / max(1, self.boards_per_panel)
        return self.width_mm * self.height_mm


def _num_key(v: float) -> str:
    return f"{float(v):g}" if float(v) != int(v) else f"{int(v)}"


def _thickness_key(v: float) -> str:
    return f"{float(v):.1f}"


def tier_rate(tiers: list[dict], x: float, key: str = "from_m2", mode: str = "step") -> float:
    tiers = sorted(tiers, key=lambda t: t[key])
    if mode == "linear":
        if x <= tiers[0][key]:
            return tiers[0]["rate"]
        for a, b in zip(tiers, tiers[1:]):
            if a[key] <= x <= b[key]:
                span = b[key] - a[key]
                f = (x - a[key]) / span if span else 0.0
                return a["rate"] + f * (b["rate"] - a["rate"])
        return tiers[-1]["rate"]
    rate = tiers[0]["rate"]
    for t in tiers:
        if x >= t[key]:
            rate = t["rate"]
    return rate


def _at_regime(opt: dict, regime: int) -> dict:
    """The option's formula for this qty regime (by_regime rows override the common keys)."""
    if "by_regime" not in opt:
        return opt
    rows = opt["by_regime"]
    sub = {k: v for k, v in opt.items() if k != "by_regime"}
    return {**sub, **rows[min(regime, len(rows) - 1)]}


def _surcharge(opt: dict, area_m2: float, qty: int, board_fee: float, regime: int = 0,
               step: float = 0.0) -> float:
    if "by_regime" in opt:   # different formula for small-batch / production orders
        return _surcharge(_at_regime(opt, regime), area_m2, qty, board_fee, 0, step)
    amount = (
        opt.get("fixed", 0.0)
        + opt.get("per_m2", 0.0) * area_m2
        + opt.get("per_board", 0.0) * qty
        + opt.get("pct", 0.0) * board_fee
    )
    if (fb := opt.get("fixed_below")) and qty < fb["qty"]:   # extra fixed charge on small orders
        amount += fb["fixed"]
    if opt.get("round_up") and step:
        amount = _ceil(amount, step)
    return _round_cents(max(amount, opt.get("min", 0.0)))


def _option(p: dict, layer_p: dict, group: str, value: str) -> dict | None:
    lo = layer_p.get("options", {}).get(group, {})
    if value in lo:
        return lo[value]
    return p["pcb"]["options"].get(group, {}).get(value)


def quote_pcb(spec: PcbSpec, p: dict) -> Quote:
    q = Quote()
    layers_cfg = p["pcb"]["layers"]
    lp = layers_cfg.get(str(spec.layers))
    if lp is None:
        raise ValueError(f"there are no prices for boards with {spec.layers} layers, only with {', '.join(sorted(layers_cfg))}")
    if spec.qty not in p["pcb"].get("allowed_qty", [spec.qty]):
        more = min((n for n in p["pcb"]["allowed_qty"] if n > spec.qty), default=None)
        q.refuse(f"JLC sells PCBs in fixed quantities: not {spec.qty}{f', but {more}' if more else ''}")

    W, H = spec.unit_w_mm, spec.unit_h_mm          # what JLC fabricates: a board or a panel
    billed_board_mm2 = max(W * H, p["pcb"].get("min_board_area_mm2", 0.0))
    area_m2 = round(billed_board_mm2 * spec.qty / 1e6, 4)

    # Collect option surcharges first (they can disable the promo).
    opts: list[tuple[str, str, dict]] = []

    def pick(group: str, value: str, label: str) -> None:
        o = _option(p, lp, group, value)
        if o is None:
            known = {**p["pcb"]["options"].get(group, {}), **lp.get("options", {}).get(group, {})}
            q.refuse(f"unknown {group} '{value}' (known: {', '.join(sorted(known))})")
            return
        if "layers" in o and spec.layers not in o["layers"]:
            q.refuse(f"JLC doesn't offer {group} {value} on {spec.layers}-layer boards")
            return
        opts.append((f"opt.{group}", label, o))

    pick("thickness", _thickness_key(spec.thickness), f"Thickness {spec.thickness}mm")
    pick("color", spec.color.lower(), f"Color {spec.color}")
    pick("silk_color", spec.silk_color.lower(), f"Silkscreen {spec.silk_color}")
    pick("finish", spec.finish, f"Finish {spec.finish}")
    pick("outer_copper_oz", _num_key(spec.outer_copper_oz), f"Outer copper {spec.outer_copper_oz}oz")
    pick("inner_copper_oz", _num_key(spec.inner_copper_oz), f"Inner copper {spec.inner_copper_oz}oz")
    pick("via_covering", spec.via_covering, f"Vias {spec.via_covering}")
    if spec.layers >= 2 or spec.min_via is not None:
        tier = _via_tier_key(spec)
        pick("min_via", tier, f"Min via hole {tier}mm")
    pick("material", spec.material.lower(), f"Material {spec.material}")
    pick("brand", spec.brand.lower(), f"Laminate brand {spec.brand}")
    plating = spec.via_plating
    if plating == "default" and spec.via_covering in ("epoxy_filled", "copper_paste_filled"):
        o = _option(p, lp, "via_plating", "horizontal")   # the form adds it with filled vias
        if o is not None and spec.layers in o.get("layers", [spec.layers]):
            plating = "horizontal"
    pick("via_plating", plating, f"Via plating {plating}")
    if spec.impedance or int(spec.impedance_tolerance) != 20:
        pick("impedance_tolerance", str(int(spec.impedance_tolerance)), f"Impedance ±{spec.impedance_tolerance}%")
    pick("appearance", spec.appearance, f"Appearance {spec.appearance}")
    pick("silkscreen_tech", spec.silkscreen_tech, f"Silkscreen {spec.silkscreen_tech}")
    pick("package_box", spec.package_box, f"Package box {spec.package_box}")
    reports = spec.inspection_report if isinstance(spec.inspection_report, list) else [spec.inspection_report]
    for r in reports:
        pick("inspection_report", r, f"Inspection report {r}")
    pick("outline_tolerance", f"{float(spec.outline_tolerance):g}", f"Outline tolerance ±{spec.outline_tolerance}mm")
    pick("product_type", spec.product_type, f"Product type {spec.product_type}")
    pick("countersink", "none" if not spec.countersink else str(spec.countersink), f"Countersink {spec.countersink}°")
    flags = {**p["pcb"]["options"].get("flags", {}), **lp.get("options", {}).get("flags", {})}
    for name in FLAG_OPTIONS:
        if getattr(spec, name) and name in flags:
            o = flags[name]
            if "layers" in o and spec.layers not in o["layers"]:
                q.refuse(f"JLC doesn't offer {name.replace('_', ' ')} on {spec.layers}-layer boards")
                continue
            opts.append((f"opt.{name}", name.replace("_", " ").capitalize(), o))
    if spec.layers >= 4 and 0.076 <= spec.min_trace_mm < 0.09 - 1e-9:
        q.warnings.append(f"min trace {spec.min_trace_mm} mm: JLC adds 20% to the order at file review, not included here")
    elif spec.min_trace_mm < (0.09 if spec.layers >= 4 else 0.1) - 1e-9:
        q.warnings.append(f"min trace {spec.min_trace_mm} mm is below JLC's limit "
                          f"({0.09 if spec.layers >= 4 else 0.1} mm on {spec.layers}-layer boards)")
    if spec.base_material.lower() not in ("fr4", "fr-4"):
        q.refuse(f"base material {spec.base_material}: JLC quotes it on another form. The lines here are those of FR-4")

    pcb = p["pcb"]
    step = pcb.get("round_step", 0.0)
    promo = lp.get("promo")
    promo_price = None
    if promo is not None:
        fits = (
            (W <= promo["max_w"] and H <= promo["max_h"])
            or (H <= promo["max_w"] and W <= promo["max_h"])
        ) and spec.panel == "none"          # [measured] panelized orders never get the promo
        def fits_in(r: dict) -> bool:   # optional per-price size limit
            mw, mh = r.get("max_w", promo["max_w"]), r.get("max_h", promo["max_h"])
            return (W <= mw and H <= mh) or (H <= mw and W <= mh)

        # The price for the smallest listed qty >= the order (JLC's price API also answers for 2..4 boards, which the
        # form doesn't sell, with the price of 5 [measured]).
        listed = sorted({int(r["qty"]) for r in promo.get("prices", [])})
        at = next((n for n in listed if n >= spec.qty), None)
        prices = [r for r in promo.get("prices", []) if int(r["qty"]) == at and fits_in(r)]
        if "price" in promo and spec.qty <= promo.get("max_qty", 0):   # old single-price form
            prices.append({"price": promo["price"]})
        if fits and prices and spec.designs == 1 and not any(o.get("breaks_promo") for _, _, o in opts):
            promo_price = min(r["price"] for r in prices)

    reg = _regime(lp, spec.qty)
    regime_idx = _regime_index(lp, spec.qty)
    rate_add = sum(_at_regime(o, regime_idx).get("rate_add", 0.0) for _, _, o in opts)
    if promo_price is not None:
        board_fee = promo_price
        q.add("board", "Board (promo)", board_fee, f"{spec.layers}L promo")
        q.add("etest", "Electrical test", _flying_probe(reg, spec, area_m2, step))   # [measured] 1L castellated q5
    else:
        rate = reg["rate"]
        if reg.get("area_tiers"):
            rate = tier_rate(reg["area_tiers"], area_m2, "from_m2", pcb.get("tier_mode", "step"))
        rate += rate_add
        board_fee = _ceil(max(lp.get("min_board_fee", 0.0), area_m2 * rate), step)
        q.add("engineering", "Engineering fee", reg.get("engineering_fee", 0.0))
        q.add("board", "Board", board_fee, f"{area_m2:.4f} m^2 @ ${rate:.2f}/m^2")
        film = _ceil(reg.get("film_per_m2", 0.0) * billed_board_mm2 / 1e6, step)
        q.add("film", "Film", film, "production orders, per design")
        etest = _ceil(reg.get("etest_fixed", 0.0) + reg.get("etest_per_m2", 0.0) * area_m2, step)
        q.add("etest", "Electrical test", etest or _flying_probe(reg, spec, area_m2, step))
        if spec.designs > 1:
            q.add("designs", "Extra designs", (spec.designs - 1) * pcb["designs"]["per_extra_design"])

    bb = pcb.get("big_board")
    if bb and billed_board_mm2 / 1e6 > bb["above_m2"]:
        a = billed_board_mm2 / 1e6
        fee = bb["rate"] * (a - bb["above_m2"]) * (bb["base_m2"] + a * spec.qty)
        fee = _ceil(fee, step) if bb.get("round_up") else round(fee, 2)
        q.add("big_board", "Large board fee", fee, f"{a:.4f} m^2 per board")
    ls = pcb.get("long_side")
    if ls and max(W, H) >= ls["from_mm"]:
        q.add("long_side", "Long board fee", _surcharge(ls, area_m2, spec.qty, board_fee, regime_idx, 0.01),
              f"side {max(W, H):g} mm")

    # Edge rounding / deburring on small boards, by shortest side.
    short = min(W, H)
    for t in sorted(pcb.get("edge_rounding", []), key=lambda t: t["max_mm"]):
        if short <= t["max_mm"]:
            q.add("edge_rounding", "Deburring/edge rounding", round(t["per_board"] * spec.qty, 1), f"side {short:g} mm")
            break

    for key, label, o in opts:
        if promo_price is not None and o.get("free_with_promo"):
            continue
        q.add(key, label, _surcharge(o, area_m2, spec.qty, board_fee, regime_idx, step))

    # JLC adds "Confirm production file" by itself on big orders.
    cpf = pcb.get("auto_confirm_file")
    if cpf and spec.auto_confirm_file and not spec.confirm_production_file and q.total > cpf["above_total"]:
        q.add("opt.confirm_production_file", "Confirm production file (auto)", cpf["fee"],
              f"order > ${cpf['above_total']:g}")
    return q


FLAG_OPTIONS = ("castellated", "gold_fingers", "gold_fingers_bevel", "impedance", "remove_order_number",
                "confirm_production_file", "blind_slots", "edge_plating", "press_fit", "backdrill",
                "kelvin_test", "impedance_report", "paper_between", "no_xout", "humidity_card",
                "ul_marking", "barcode_2d")
VIA_HOLES = (0.3, 0.25, 0.2, 0.15, 0.1)


def _flying_probe(reg: dict, spec: PcbSpec, area_m2: float, step: float) -> float:
    """'Flying Probe Fully Test' charge: on for castellated boards unless spec.flying_probe says."""
    fp = reg.get("flying_probe")
    on = spec.flying_probe if spec.flying_probe is not None else spec.castellated
    if not fp or not on:
        return 0.0
    return _ceil(fp.get("fixed", 0.0) + fp.get("per_m2", 0.0) * area_m2, step)


def _via_tier_key(spec: PcbSpec) -> str:
    """JLC's 'min via hole' choice: the given one, else the tier the smallest hole needs."""
    if spec.min_via is not None:
        return f"{float(str(spec.min_via).split('/')[0]):g}"
    for h in VIA_HOLES:
        if spec.min_hole_mm >= h - 0.005:
            return f"{h:g}"
    return f"{VIA_HOLES[-1]:g}"


def _ceil(x: float, step: float) -> float:
    if not step or x <= 0:
        return x
    return round(math.ceil(round(x / step, 6)) * step, 4)


def _regime_index(lp: dict, qty: int) -> int:
    regs = sorted(lp.get("regimes") or [{"from_qty": 1}], key=lambda r: r["from_qty"])
    return max(i for i, r in enumerate(regs) if qty >= r["from_qty"] or i == 0)


def _regime(lp: dict, qty: int) -> dict:
    regs = lp.get("regimes")
    if not regs:   # legacy: single regime from top-level keys
        return {"rate": 0.0, "area_tiers": lp.get("area_tiers"), "engineering_fee": lp.get("engineering_fee", 0.0)}
    chosen = regs[0]
    for r in sorted(regs, key=lambda r: r["from_qty"]):
        if qty >= r["from_qty"]:
            chosen = r
    return chosen


# ---------------------------------------------------------------------------
# Assembly
# ---------------------------------------------------------------------------

@dataclass
class PcbaSpec:
    tier: str = "economic"          # economic | standard
    qty: int = 5                    # boards assembled (all boards, not panels)
    sides: int = 1                  # 1 = one side, 2 = both sides
    stencil_sides: int | None = None  # sides with SMT parts; None = sides [measured: THT-only bottom, one stencil]
    designs: int = 1
    smt_joints: int = 0             # per board
    extra_smt_joints: int = 0       # whole order: joints of attrition parts (standard bills them)
    tht_joints: int = 0             # per board (manual / wave)
    extra_tht_joints: int = 0       # whole order: joints of spare THT parts (billed too)
    pre_reflow_joints: int = 0      # per board (THT pin-in-paste)
    unique_basic: int = 0
    unique_extended: int = 0        # non-preferred extended
    unique_preferred: int = 0       # preferred extended
    parts_cost: float = 0.0         # total component cost for the whole order
    xray_components: int = 0        # per board
    confirm_placement: bool = False
    nitrogen: bool | None = None    # "Nitrogen reflow soldering"; None = the quote page's default
                                    # (locked on for Economic, off for Standard)
    flex: bool = False
    board_area_cm2: float = 0.0     # one board; filled from the PCB spec
    panel_boards: int = 1           # boards per panel (JLC counts some fees per panel)
    array_area_cm2: float = 0.0     # one panel as JLC counts it; 0 = board_area_cm2 * panel_boards
    pcb: PcbSpec = field(default_factory=PcbSpec)   # the board, for fixtures and the limits of Economic
    standard_only: bool = False     # the BOM has a part that JLC places in Standard only
    depanel: bool = False           # "Depanel boards & edge rail before delivery"
    baking: bool = False            # "Bake Components" (moisture-sensitive parts, MSL 5 and up)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "PcbaSpec":
        s = _from_dict(cls, d)
        if not s.qty > 0:
            raise ValueError(f"qty must be positive, not {s.qty}")
        return s

    @property
    def units(self) -> int:
        """Panels (or boards when not panelized) going through the line."""
        return math.ceil(self.qty / max(1, self.panel_boards))

    @property
    def unit_area_cm2(self) -> float:
        return self.array_area_cm2 or self.board_area_cm2 * self.panel_boards


def pcba_defaults_from_pcb(a: dict, pcb: PcbSpec) -> dict:
    """Fill the PcbaSpec fields that follow from the PCB (sizes, panel) into a dict."""
    a = {**a, "pcb": pcb}
    a.setdefault("board_area_cm2", pcb.single_board_mm2 / 100)
    a.setdefault("panel_boards", pcb.boards_per_panel)
    a.setdefault("designs", pcb.designs)    # [measured] each extra design adds a setup fee
    if pcb.panel != "none":
        a.setdefault("array_area_cm2", pcb.unit_w_mm * pcb.unit_h_mm / 100)
    return a


def _tiered_cost(tiers: list[dict], n: int) -> float:
    """Single rate selected by total count (JLC style: whole quantity billed at the tier rate)."""
    if n <= 0:
        return 0.0
    return n * tier_rate(tiers, n, "from", "step")


def _economic_boards(p: dict, layers: int, thickness: float, color: str) -> list[dict]:
    return [r for r in p["pcba"]["economic"]["boards"] if r["layers"] == layers and abs(r["thickness"] - thickness) < 1e-6
            and color.lower() in r["colors"]]


def assumed_finish(pcb: dict, p: dict) -> str:
    """For an assembled board whose files name no finish: lead-free HASL, or the one Economic takes this board with."""
    rows = _economic_boards(p, pcb.get("layers", 2), pcb.get("thickness", 1.6), pcb.get("color", "green"))
    taken = [f for r in rows for f in r["finishes"]]
    return next((f for f in ("hasl_lead_free", "hasl_leaded", "enig") if f in taken), "hasl_lead_free")


def economic_refusal(s: PcbaSpec, p: dict) -> str:
    """Why JLC wouldn't assemble this order in Economic, "" when it would."""
    e, pcb = p["pcba"]["economic"], s.pcb
    if pcb.panel == "jlc":
        return "a 'Panel by JLCPCB' (V-cut) panel needs Standard"
    for name in e["not_with"]:
        if getattr(pcb, name):
            return f"{name.replace('_', ' ')} needs Standard"
    if pcb.outer_copper_oz not in e["outer_copper_oz"]:
        return f"{_num_key(pcb.outer_copper_oz)} oz copper needs Standard"
    board = f"{pcb.layers}-layer {_num_key(pcb.thickness)} mm {pcb.color.lower()} {pcb.finish} boards"
    rows = [r for r in _economic_boards(p, pcb.layers, pcb.thickness, pcb.color) if pcb.finish in r["finishes"]]
    if not rows:
        return f"{board} need Standard"
    lo, hi = rows[0]["qty"]
    if not lo <= max(s.units, 2) <= hi:     # neither tier takes a single board
        return f"{board} are taken from {lo} to {hi} pieces, this order has {s.units}"
    if s.flex:
        return "flex boards need Standard"
    if s.standard_only:
        return "the BOM has Standard-only parts"
    if s.sides not in e["sides"]:
        return "parts on both sides need Standard"
    return ""


def _round_cents(x: float, digits: int = 2) -> float:
    """Round half up to the cent, or to other digits (JLC: 10 x 8.2705 = 82.71)."""
    return math.floor(round(x * 10 ** digits, 6) + 0.5) / 10 ** digits


def _floor_cents(x: float) -> float:
    return math.floor(round(x * 100, 6)) / 100


def _assembly_core(s: PcbaSpec, p: dict, tier: str) -> Quote:
    q = Quote(tier=tier)
    t = p["pcba"][tier]
    c = p["pcba"]["common"]
    double = s.sides == 2

    setup = t.get("setup_double", t["setup"]) if double else t["setup"]
    q.add("setup", "Setup fee", setup)
    if s.designs > 1:
        per = t.get("setup_per_extra_design_double", t["setup_per_extra_design"]) if double else t["setup_per_extra_design"]
        q.add("panel", "Extra designs (panel)", (s.designs - 1) * per)
    two_stencils = (s.stencil_sides or s.sides) == 2
    q.add("stencil", "Stencil", t.get("stencil_double", t["stencil"]) if two_stencils else t["stencil"])

    # The tier rate is picked by all joints placed, attrition parts included.
    smt_n = s.smt_joints * s.qty + s.extra_smt_joints
    smt = _tiered_cost(t["smt_tiers"], smt_n)
    q.add("smt", "SMT assembly", smt, f"{smt_n} joints")

    if s.tht_joints:
        tht_n = s.tht_joints * s.qty + s.extra_tht_joints
        q.add("hand_labor", "Hand-soldering labor", c["hand_solder_labor"])
        q.add("manual", "Manual assembly", _round_cents(_tiered_cost(c["manual_tiers"], tht_n)), f"{tht_n} joints")
    if s.pre_reflow_joints:
        q.add("pre_reflow", "Pre-reflow soldering", s.pre_reflow_joints * s.qty * c["pre_reflow_per_joint"])

    feeder = (
        s.unique_basic * t["feeder_basic"]
        + s.unique_extended * t["feeder_extended"]
        + s.unique_preferred * t["feeder_preferred"]
    )
    q.add("feeder", "Feeder loading", feeder)
    if t.get("single_board_min") and s.smt_joints:
        q.add("single_board", "Single board assembly surcharge",
              max(0.0, t["single_board_min"] * s.units - setup - feeder - smt), f"${t['single_board_min']} per board")

    if t["packing_fixed"] or t["packing_per_m2"]:
        # one board or array to 4 decimals of m^2 (that rounding rests on one panel of 102x102)
        m2 = _ceil(round(s.unit_area_cm2 / 1e4, 4) * s.units, 0.01)
        q.add("packing", "Packing", _floor_cents(t["packing_fixed"] + t["packing_per_m2"] * m2))
    if s.unit_area_cm2 > c["large_size_cm2"]:
        q.add("large_size", "Large size", c["large_size_fee"], f"{s.unit_area_cm2:.0f} cm^2 per panel/board")
    if s.xray_components:
        n = s.xray_components * s.qty
        q.add("xray", "X-ray inspection", _tiered_cost(c["xray_tiers"], n), f"{n} components")
    when = t.get("fixture_when", "always")
    if t.get("fixtures") and (s.flex or s.pcb.thickness <= t.get("fixture_max_thickness", 0.0) + 1e-9
                              or when == "always" or (when == "double" and double)
                              or (when == "tht" and s.tht_joints)
                              or (when == "double_tht" and double and s.tht_joints)):
        count = 0
        for row in sorted(c["fixture_rigid"], key=lambda r: r["from"]):
            if s.units >= row["from"]:
                count = row["count"]
        if s.flex and double:
            count *= 2                      # [guess]
        price = c["fixture_price_flex"] if s.flex else c["fixture_price_rigid"]
        q.add("fixtures", "Fixtures", _round_cents(count * price), f"{count} x ${price}")
    return q


def _add_services(q: Quote, s: PcbaSpec, p: dict) -> None:
    """Paid extras. JLC leaves them out when it compares Standard with Economic."""
    c = p["pcba"]["common"]
    if s.confirm_placement:
        q.add("confirm", "Confirm parts placement", c["confirm_placement"])
    if s.nitrogen if s.nitrogen is not None else s.tier == "economic":
        n2 = p["pcba"][s.tier]["nitrogen_reflow"]
        sides = s.sides if s.tier == "standard" else 1
        q.add("nitrogen", "Nitrogen reflow soldering", _round_cents(n2["fixed"] + n2["per_unit"] * s.units * sides))
    if s.depanel:
        d = c["depanel"]
        more = max(0, s.panel_boards - d["boards_included"]) * d["per_extra_board"]
        q.add("depanel", "Depaneling", _round_cents(d["fixed"] + s.units * (d["per_unit"] + more)),
              "JLC charges it after the review")
    if s.baking:
        q.add("baking", "Component baking", c["baking"], "JLC charges it after the review")


def quote_pcba(s: PcbaSpec, p: dict) -> Quote:
    refused = economic_refusal(s, p)
    q = _assembly_core(s, p, s.tier)
    if s.units < 2:
        q.refuse("JLC assembles at least 2 boards or panels")
    if s.tier == "economic" and refused:
        q.refuse(f"JLC doesn't offer Economic assembly for this order: {refused}. Set pcba.tier = \"standard\".", "tier")
    if s.tier == "standard" and not refused and s.pcb.layers in p["pcba"]["standard"]["handling_layers"]:
        econ = _assembly_core(s, p, "economic").total
        need = p["pcba"]["standard"]["handling_min_gap"]
        if q.total - econ < need:
            q.add("handling", "Handling fee", round(need - (q.total - econ), 2),
                  f"Economic would cost ${econ:.2f}; Standard is billed at least ${need:g} above it")
    _add_services(q, s, p)
    q.add("parts", "Components", _round_cents(s.parts_cost))   # JLC rounds the line to cents
    return q
