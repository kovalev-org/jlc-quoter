"""Prices of 3D printed parts (JLC3DP). Pure functions of (spec, params) -> PrintQuote.

What the quote form publishes (materials, colours, rates per gram, limits) is in printing.json, written by
scripts/read_jlc3dp.mjs. The rules it doesn't publish are measured and stand in params.toml under [printing].
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field, replace
from typing import Any

from .model import Quote, _from_dict, _round_cents

BUILDS = ("standard", "expedited")


@dataclass
class PrintSpec:
    material: str = "9600 Resin"
    color: str = ""                 # empty: the first one of the material
    finish: list | None = None      # None: what the form preselects. Otherwise any number, "sanding,spray-painting/matte/red"
    inserts: int = 0                # brass threaded inserts per piece
    insert_size: str = ""           # "M3*4*5"; every size costs the same
    qty: int = 1
    build: str = "standard"         # standard | expedited
    volume_cm3: float = 0.0
    area_cm2: float = 0.0           # needed for the finishes charged by surface
    size: str | list = ""           # the box around the part in mm, "40x30x20"
    bodies: int = 1                 # separate ones in the model file. The form prices no file with several
    other_inserts: bool = False     # another part of the same order gets threaded inserts too

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "PrintSpec":
        size = d.get("size") or [0, 0, 0]
        try:
            size = sorted((float(v) for v in (size.lower().split("x") if isinstance(size, str) else size)), reverse=True)
            if len(size) != 3 or not all(0 <= v < math.inf for v in size):
                raise ValueError
        except (TypeError, ValueError):
            raise ValueError(f"size must look like 40x30x20 (mm), not {d['size']!r}") from None
        d = {**d, "size": size}
        for name in ("material", "color"):          # 8228 and 9600 are names here
            if type(d.get(name)) is int:
                d[name] = str(d[name])
        finish = d.pop("finish", None)
        if finish in ("none", ["none"], False):     # finish=no is False
            d["finish"] = []
        elif finish not in ("", None):
            d["finish"] = finish.split(",") if isinstance(finish, str) else finish
            if not isinstance(d["finish"], list) or not all(isinstance(f, str) for f in d["finish"]):
                raise ValueError(f"finish must be text or a list of texts, not {finish!r}")
        s = _from_dict(cls, d)
        if not 0 < s.volume_cm3 < math.inf:
            raise ValueError("a printed part needs its volume: name a model file, or set volume_cm3")
        for name, n, least in (("qty", s.qty, 1), ("inserts", s.inserts, 0)):
            if n % 1 or not least <= n < math.inf:
                raise ValueError(f"{name} must be a whole number, at least {least}")
        if s.build not in BUILDS:
            raise ValueError(f"build must be one of {', '.join(BUILDS)}, not {s.build!r}")
        return s


@dataclass
class PrintQuote(Quote):
    title: str = ""
    material: str = ""        # what was priced, defaults filled in: keys of printing.json
    color: str = ""
    finish: list[str] = field(default_factory=list)
    hours: int = 0            # build time
    kg: float | None = None   # of all pieces, as JLC counts them for delivery. It takes their size


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def mm(size: list[float]) -> str:
    return "x".join(f"{v:g}" for v in size) + " mm"


def _pick(what: str, wanted: str, names: dict[str, str]) -> str:
    """The key in `names` (key -> its words) that is `wanted`, or the only one that has all its words."""
    words = slug(wanted)
    found = [k for k, v in names.items() if v == words] or [
        k for k, v in names.items() if words and set(words.split("-")) <= set(v.split("-"))]
    if len(found) == 1:
        return found[0]
    why = f"{wanted!r} fits several" if found else f"JLC3DP has no {what} {wanted!r}"
    raise ValueError(f"{why}. Choose one of: {', '.join(found or names)}")


def _finishes(s: PrintSpec, m: dict, q: PrintQuote, rules: dict) -> list[str]:
    """The finishes of the part as "kind" or "kind/look", checked against what the form offers for this colour."""
    color, name = m["colors"][q.color], f"{m['name']} {q.color}"
    offered, small = color["finishes"], rules["sanding_min_cm3"]        # nothing is sanded in a smaller box
    too_small = 0 < math.prod(s.size) < small * 1000
    if s.finish is None:
        kind = color["preselected"]
        if kind == "sanding" and too_small:
            q.warnings.append(f"Not sanded: JLC3DP sands no part whose box is under {small:g} cm3.")
            return []
        return [kind] if kind else []
    wanted = ["/".join(map(slug, w.split("/"))) for w in s.finish]
    for w in wanted:
        kind, _, look = w.partition("/")
        if kind not in offered:
            others = [c for c, other in m["colors"].items() if kind in other["finishes"]]
            q.refuse(f"JLC3DP offers no {kind.replace('-', ' ')} for {name}, only: {', '.join(offered) or 'no finish at all'}."
                     + (f" In {' and '.join(others)} it does." if others else ""))
        elif offered[kind] and look not in offered[kind]:
            q.refuse(f"Choose how: {', '.join(f'{kind}/{o}' for o in offered[kind])}.")
        elif look and not offered[kind]:
            q.refuse(f"{kind} comes in one kind only: write {kind!r}.")
        elif kind == "sanding" and too_small:
            q.refuse(f"JLC3DP sands no part whose box is under {small:g} cm3. Set finish = \"none\".")
    kinds = [w.partition("/")[0] for w in wanted]
    if len(set(kinds)) < len(kinds):
        q.refuse("The same finish is there twice.")
    for kind in color["required"]:
        if kind not in kinds:
            q.refuse(f"JLC3DP's form doesn't let you leave out {kind.replace('-', ' ')} for {name}.")
    return wanted


def _check_size(s: PrintSpec, m: dict, q: PrintQuote) -> None:
    if not s.size[0]:
        if m["hollow"]:
            q.refuse(f"{m['name']} costs more when the part fills little of its box: set size.")
        q.warnings.append("No size given: JLC3DP's size limits and its fee for large parts aren't checked.")
        return
    if any(v < low for v, low in zip(s.size, m["min_mm"])):
        hint = " If the model was drawn in inches or metres, scale it to mm." if s.size[0] < 5 else ""
        q.refuse(f"Too small for {m['name']}: {mm(s.size)}, the least is {mm(m['min_mm'])}.{hint}")
    if any(v > high for v, high in zip(s.size, m["max_mm"])):
        q.refuse(f"Too large for {m['name']}: {mm(s.size)}, the most is {mm(m['max_mm'])}.")


def quote_print(s: PrintSpec, p: dict) -> PrintQuote:
    """Price one kind of part."""
    rules = p["printing"]
    yuan = rules["yuan_per_usd"]
    key = _pick("material", s.material, {k: k for k in rules["materials"]})
    m = rules["materials"][key]
    colors = m["colors"]
    color_name = _pick(f"{m['name']} in the colour", s.color, {c: slug(c) for c in colors}) if s.color else next(iter(colors))
    color = colors[color_name]
    q = PrintQuote(material=key, color=color_name)
    if s.bodies > 1:
        q.refuse(f"The file holds {s.bodies} separate bodies. JLC3DP's form calls that an assembly and gives no price: save "
                 "each body as a file of its own.")
    finishes = q.finish = _finishes(s, m, q, rules)
    looks = [f.replace("-", " ").replace("/", " ") for f in finishes]
    q.title = f"3D print {', '.join([m['name'] + ' ' + color_name, *looks])} x{s.qty}"
    _check_size(s, m, q)
    if s.inserts and not color["inserts"]:
        q.refuse(f"JLC3DP puts no threaded inserts into {m['name']}.")
    if s.insert_size and s.insert_size not in rules["inserts"]:
        q.refuse(f"JLC3DP has no insert {s.insert_size!r}, only: {', '.join(rules['inserts'])}.")
    if s.qty > m["max_qty"]:
        q.refuse(f"JLC3DP takes at most {m['max_qty']} pieces of {m['name']} in one order.")

    volume = _round_cents(s.volume_cm3) or 0.01
    grams = volume * m["density"]
    batch = s.qty >= m["batch"]["pieces"] and s.qty * grams >= m["batch"]["kg"] * 1000
    lead = m["lead"].get(s.build)
    if not lead:
        q.refuse(f"JLC3DP has no {s.build} build for {m['name']}.")
    elif s.size[0] and any(v > high for v, high in zip(s.size, lead.get("max_mm", s.size))):
        q.refuse(f"JLC3DP builds {m['name']} {s.build} only up to {mm(lead['max_mm'])}.")
    elif batch and not lead["batch_hours"]:
        q.refuse(f"JLC3DP has no {s.build} build for {m['batch']['pieces']} pieces or more that weigh "
                 f"{m['batch']['kg']} kg together.")
    for kind in (f.partition("/")[0] for f in finishes):
        if kind not in color["finishes"]:
            continue                 # refused above
        if kind not in rules["finishes"]:
            q.refuse(f"The price of {kind.replace('-', ' ')} hasn't been measured yet.")
        elif rules["finishes"][kind].get("per_cm2") and not s.area_cm2:
            q.refuse(f"{kind.replace('-', ' ').capitalize()} is charged by surface: set area_cm2.")
    if q.refused:
        return q

    # Per piece, each part of the price rounded to the cent
    box = math.prod(_round_cents(v / 10) for v in s.size)
    large = 0.0
    if s.size[0] >= m["large"]["from_mm"]:
        large = _round_cents(_round_cents(box / rules["box_cm3_per_kg"], 4) * m["large"]["per_kg"] / yuan)
    piece = _round_cents(max(lead["minimum"], grams * lead["per_gram"] + large) * color["coefficient"])
    at_minimum = piece <= lead["minimum"] * color["coefficient"]
    note = f"{s.qty} x {piece:.2f}, " + ("the minimum per piece" if at_minimum else f"{grams:.1f} g at ${lead['per_gram']:g}/g")
    if large:
        note += f", {large:.2f} of it for the size"
    if m["discount_percent"]:
        note += f", {m['discount_percent']:g}% off"
        q.warnings.append(f"The {m['discount_percent']:g}% off on {m['name']} was there on {rules['read']} and can end any day.")
    q.add("material", f"{m['name']}, {color_name}", _round_cents(piece * s.qty * (1 - m["discount_percent"] / 100)), note)
    if m["hollow"] and box and volume / box < m["hollow"]["below"]:
        fee = _round_cents(m["hollow"]["fee"] / yuan * (1 - volume / box))
        q.add("hollow", "Hollow part", fee * s.qty, f"fills {volume / box:.0%} of its box")
    hours = lead["batch_hours"] if batch else lead["hours"]
    extras = []
    for f, look in zip(finishes, looks):
        rate = rules["finishes"][f.partition("/")[0]]
        hours += rate["hours"]
        if key in rate.get("only", [key]):
            by_size = rate.get("per_cm2", 0.0) * _round_cents(s.area_cm2) + rate.get("per_cm3", 0.0) * volume
            extras.append((look, max(rate.get("minimum", 0.0), by_size)))
    if s.inserts:
        rate = rules["insert"]
        hours += rate["hours"]
        least = rate["minimum" if s.qty > 1 or s.other_inserts else "minimum_single"]
        extras.append((f"{s.inserts} threaded insert{'s' * (s.inserts > 1)}", max(least, s.inserts * rate["each"])))
        q.warnings.append("The form asks for a drawing that shows where the threaded inserts go.")
    fee = _round_cents(sum(fee for _, fee in extras) / yuan)      # the form shows one sum for all of them
    each = "".join(f", {name} {fee / yuan:.2f}" for name, fee in extras) if len(extras) > 1 else ""
    q.add("finishing", ", ".join(name for name, _ in extras).capitalize(), fee * s.qty, f"{s.qty} x {fee:.2f}{each}")
    if s.size[0] >= rules["review"]["from_mm"]:
        q.warnings.append(f"{s.size[0]:g} mm long: JLC3DP's engineers may add a charge after they look at the part, from "
                          f"${rules['review']['from_usd']:g} a piece by its help page. It isn't in this price.")
    q.hours = hours
    if box:
        packing = rules["packing"]
        piece_kg = max(_round_cents(grams) / 1000, _round_cents(box / packing["box_cm3_per_kg"]))
        q.kg = _round_cents(packing["factor"] * piece_kg * s.qty)
    return q


def catalogue(p: dict) -> dict:
    """Everything JLC3DP offers, as read from its form, and the countries with delivery prices."""
    keys = ("source", "read", "technologies", "inserts", "materials")
    return {**{k: p["printing"][k] for k in keys}, "countries": list(p["printing"]["delivery"]["countries"])}


def delivery(quotes: list[PrintQuote], country: str, p: dict) -> dict:
    """The weight of the packed order and what each delivery service that takes it costs, cheapest first."""
    table, packing = p["printing"]["delivery"], p["printing"]["packing"]
    services = table["countries"].get(str(country).upper())
    if services is None:
        raise ValueError(f"no delivery prices for {country!r}, only for {', '.join(table['countries'])}")
    out = dict(country=country.upper(), read=table["read"], kg=None, services=[])
    if any(q.kg is None for q in quotes):
        return dict(out, note="Delivery goes by size as well as by weight: give every part its size.")
    kg = out["kg"] = _round_cents(sum(q.kg for q in quotes) * packing["order_factor"] + packing["parcel_kg"])
    total = sum(q.total for q in quotes)
    step = next((n for n, step in enumerate(table["kg"]) if kg <= step), None)
    if step is None:
        return dict(out, note=f"Delivery prices were read up to {table['kg'][-1]:g} kg only.")
    for name, s in services.items():
        if s["cost"][step] is not None and total <= (s["max_usd"] or math.inf):
            out["services"].append(dict(service=name, cost=s["cost"][step], days=s["days"]))
    out["services"].sort(key=lambda s: s["cost"])
    return out


def compare(s: PrintSpec, p: dict) -> list[dict]:
    """The same part in every material, in its first colour with the finish the form preselects and without inserts: price and
    hours for both builds, or why JLC3DP doesn't offer it."""
    rows = []
    for key, m in p["printing"]["materials"].items():
        row = dict(material=key, name=m["name"], technology=m["technology"], colors=list(m["colors"]))
        for build in BUILDS:
            q = quote_print(replace(s, material=key, color="", finish=None, inserts=0, insert_size="", build=build), p)
            row.update(color=q.color, finish=q.finish)
            row[build] = dict(total=None, why=next(iter(q.refused.values()))) if q.refused else dict(total=q.total, hours=q.hours)
        rows.append(row)
    return sorted(rows, key=lambda r: (r["standard"]["total"] is None, r["standard"]["total"]))
