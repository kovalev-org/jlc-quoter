"""jlcq command line."""

from __future__ import annotations

import argparse
import json
import sys
import tomllib
import zipfile
from collections.abc import Iterable
from pathlib import Path

from . import bom as B
from . import calibrate as C
from . import params as P
from . import probe
from .parts import PartDB
from .model import PcbSpec, Quote, quote_pcb
from .jobs import EXCLUDES, Item, _detect_files, _pads, order_json, pcb_title, quote_order, replace_unsold
from .printing import catalogue, mm
from .shape import FORMATS

NO_PRICE = 3     # exit code when something in the order has no price


def _parse_val(v: str):
    lv = v.lower()
    if lv in ("true", "yes", "on"):
        return True
    if lv in ("false", "no", "off"):
        return False
    try:
        return int(v)
    except ValueError:
        pass
    try:
        return float(v)
    except ValueError:
        return v


def _sets(pairs: list[str] | None) -> dict:
    out = {}
    for s in pairs or []:
        k, eq, v = s.partition("=")
        if not eq:
            raise ValueError(f"expected KEY=VAL, got {s}")
        out[k.strip()] = _parse_val(v.strip())
    return out


def _numbers(text: str) -> list[int]:
    try:
        return [int(x) for x in text.split(",")]
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected whole numbers, like 5 or 5,10,50, not {text!r}") from None


def _html(name: str) -> Path:
    if not name.lower().endswith(".html"):      # it could be a model that this would overwrite
        raise argparse.ArgumentTypeError(f"the page needs a name that ends in .html, not {name!r}")
    return Path(name)


def print_quote(title: str, q: Quote, per: int | None = None, unit: str = "board", facts: Iterable[str] = ()) -> None:
    print(f"== {title}")
    for l in q.lines:
        note = f"  ({l.note})" if l.note else ""
        print(f"  {l.label:<34} {l.amount:>10.2f}  [{l.key}]{note}")
    if q.price is None and not q.lines:
        print("  NO PRICE")
    else:
        each = f"   ${q.total / per:.4f}/{unit}" if per else ""
        print(f"  {'TOTAL' if q.price is not None else 'PARTIAL TOTAL':<34} {q.total:>10.2f}{each}")
    for fact in facts:
        print(f"  {fact}")
    print_warnings(q.warnings)


def print_warnings(warnings: list[str]) -> None:
    for w in dict.fromkeys(warnings):
        print(f"  ! {' '.join(w.split())}")        # one line, whatever a file name holds


# ---------------------------------------------------------------------------
# The commands. Those that quote return whether everything has a price; main() makes the exit code of it.

def cmd_pcb(a, p) -> bool:
    return show_order({"pcb": {"qty": PcbSpec.qty, **_sets(a.set)}}, Path(), a, p)


def _db(a) -> PartDB:
    return PartDB(offline=getattr(a, "offline", False), refresh=getattr(a, "refresh", False))


def print_bom(st: B.BomStats) -> None:
    print(f"  {'part':<10} {'type':<9} {'mnt':<3} {'/bd':>4} {'jts':>4} {'buy':>6} {'unit $':>9} {'cost $':>9} src  joints via  description")
    for l in st.lines:
        print(f"  {l.part[:10]:<10} {l.type:<9} {l.mount:<3} {l.per_board:>4} {l.joints:>4} {l.buy:>6} "
              f"{l.unit:>9.4f} {l.cost:>9.2f} {l.price_from:<4} {l.joints_from:<11} {l.desc[:40]}")
    print_warnings(st.warnings)


def cmd_quote(a, p) -> bool:
    db = _db(a)
    try:
        return _quote(a, p, db)
    finally:
        db.save()      # what was looked up stays, even when the BOM has an error


def _quote(a, p, db) -> bool:
    path = Path(a.job)
    if path.suffix.lower() == ".toml":
        if a.bom or a.cpl:
            raise ValueError("Set bom and cpl in the job or supply a Gerber zip/folder directly")
        job = tomllib.loads(path.read_text())
    elif path.suffix.lower() in FORMATS:
        raise ValueError(f"{path.name} is a model of a printed part: use `jlcq print {path.name}`")
    else:
        key = "design" if path.suffix == ".kicad_pcb" else "gerbers"
        job = {"pcb": {key: str(path.resolve())}}
        if a.cpl and not a.bom:
            raise ValueError("--cpl requires --bom")
        if a.bom:
            job["pcba"] = {"bom": str(Path(a.bom).resolve())}
            if a.cpl:
                job["pcba"]["cpl"] = str(Path(a.cpl).resolve())
        path = path.resolve()
    for k, v in _sets(a.set).items():
        sect, _, key = k.partition(".")
        if sect not in ("pcb", "pcba") or not key:
            raise ValueError(f"-s takes pcb.KEY=VAL or pcba.KEY=VAL here, not {k}. Printed parts are changed in the order file")
        job.setdefault(sect, {})[key] = v
    return show_order(job, path.parent, a, p, db)


def cmd_print(a, p) -> bool:
    sets = _sets(a.set)
    return show_order({"print": [{"file": f, **sets} for f in a.files] or [sets]}, Path(), a, p)


def show_order(job: dict, folder: Path, a, p: dict, db: PartDB | None = None) -> bool:
    """Print an order for each quantity asked for: in full for one, as a table of price breaks for several."""
    qtys, cache, orders, errors = a.qty or [None], {}, [], []
    if (a.html or a.compare) and len(qtys) > 1:
        raise ValueError(f"--{'html' if a.html else 'compare'} takes one quantity")
    for q in qtys:
        try:
            items = quote_order(job, folder, p, q, db, cache=cache)
            orders.append((items, order_json(q, items, a.to, p, compare_prints=bool(a.compare or a.html))))
        except ValueError as e:
            errors.append(e)
            orders.append(([], dict(qty=q, total=None, complete=False, items=[], error=str(e))))
    if len(errors) == len(qtys):       # it isn't about the quantity
        raise errors[0]
    if a.html:
        from .reports import page
        a.html.write_text(page("prints", "savedOrder", orders[0][1]))
    if a.json:
        print(json.dumps(dict(currency="USD", excludes=EXCLUDES, orders=[order for _, order in orders])))
    elif len(orders) == 1:
        _print_order(*orders[0], with_materials=a.compare)
    else:
        _print_breaks(orders)
    return all(order["complete"] for _, order in orders)


def _print_order(items: list[Item], order: dict, with_materials: bool) -> None:
    for n, i in enumerate(items):
        if n:
            print()
        if i.bom:
            print_bom(i.bom)
            print(f"\n  BOM: {i.bom.smt_joints} SMT + {i.bom.tht_joints} THT joints/{i.unit}, "
                  f"{i.bom.unique_basic} basic / {i.bom.unique_extended} extended / "
                  f"{i.bom.unique_preferred} preferred unique, {i.bom.sides} side(s)\n")
        facts = []
        if i.kind == "print":
            surface = f", {i.spec.area_cm2:g} cm2 of surface" if i.spec.area_cm2 else ""
            facts.append(f"Each piece {i.spec.volume_cm3:g} cm3{surface}{f', {mm(i.spec.size)}' if i.spec.size[0] else ''}")
            if i.quote.hours:
                facts.append(f"Build time {i.quote.hours / 24:g} days, without delivery")
        print_quote(i.title, i.quote, i.qty, i.unit, facts)
        if with_materials:
            print_materials(order["items"][n]["materials"])
    if len(items) > 1:
        total = sum(i.quote.total for i in items)
        label = "ORDER TOTAL" if order["complete"] else "PARTIAL TOTAL, NOT EVERYTHING HAS A PRICE"
        boards = [i for i in items if i.kind != "print"]
        each = f"   ${total / boards[-1].qty:.4f}/{boards[-1].unit}" if boards else ""
        print(f"\n== {label} (excl. shipping/tax) {total:.2f}{each}")
    missing = [part for i in items if i.bom for part in i.bom.not_in_library]
    if missing:
        print(f"  ! Not in JLC's assembly library according to jlcsearch: {', '.join(missing)}. JLC may refuse "
              "to place them. Check them on the order form before relying on this total.")
    if d := order.get("print_delivery"):
        weight = f", {d['kg']:.2f} kg packed" if d["kg"] else ""
        print(f"\n== Delivery of the printed parts to {d['country']}{weight} (prices of {d['read']}, not in the total)")
        for s in d["services"]:
            print(f"  {s['service']:<34} {s['cost']:>10.2f}  {s['days']}")
        print_warnings([d["note"]] if "note" in d else [])


def print_materials(rows: list[dict]) -> None:
    print("\n  Every material in its first colour, with the finish the form preselects and without inserts:")
    print(f"  {'material':<24} {'':<4} {'standard':>10} {'days':>5} {'expedited':>10} {'days':>5}  colours")
    for r in rows:
        cells = "".join(f" {b['total']:>10.2f} {b['hours'] / 24:>5g}" if b["total"] is not None else f" {'-':>10} {'':>5}"
                        for b in (r["standard"], r["expedited"]))
        print(f"  {r['material']:<24} {r['technology']:<4}{cells}  {r['standard'].get('why') or ', '.join(r['colors'])}")


def _print_breaks(orders: list[tuple[list[Item], dict]]) -> None:
    kinds = {i.kind for items, _ in orders for i in items}
    assembly = "assembly" in kinds
    columns = [k for k in ("pcb", "assembly", "parts", "print") if k in kinds or (k == "parts" and assembly)]
    if len(kinds) == 1:
        columns = []            # it would repeat the total
    heads = {"parts": "(parts)", "print": "printed"}
    panels = not assembly and any(i.unit == "panel" or i.kind == "pcb" and i.qty != order["qty"] for items, order in orders for i in items)
    print(f"{'panels' if panels else 'qty':>6}" + "".join(f" {heads.get(k, k):>10}" for k in columns) + f" {'total':>10} {'per unit':>10}"
          + "  tier / unit" * assembly)
    warnings = []
    for items, order in orders:
        qty = order["qty"]
        if "error" in order:
            print(f"{qty:>6}  n/a: {order['error']}")
            continue
        warnings += [w for i in items for w in i.quote.warnings + (i.bom.warnings if i.bom else [])]
        total = order["total"]
        if total is None:
            print(f"{qty:>6}  incomplete: not everything has a price")
            continue
        cost = {k: sum(i.quote.total for i in items if i.kind == k) for k in kinds}
        built = next((i.quote for i in items if i.kind == "assembly"), None)
        cost["parts"] = built.items().get("parts", 0.0) if built else 0.0
        first = items[0]
        per = first.qty if first.kind == "pcb" and not built else qty
        print(f"{qty:>6}" + "".join(f" {cost[k]:>10.2f}" for k in columns) + f" {total:>10.2f} {total / per:>10.4f}"
              + (f"  {built.tier} / {first.unit}" if built else ""))
    for _, order in orders:
        if d := order.get("print_delivery"):
            best = f"{d['services'][0]['cost']:.2f}, {d['services'][0]['service']}" if d["services"] else d.get("note", "no service takes it")
            print(f"  Cheapest delivery of the printed parts to {d['country']}, not in the total, for {order['qty']}: {best}")
    print_warnings(warnings)


def _toml_val(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return f"{v:g}" if isinstance(v, float) else str(v)
    return json.dumps(v, ensure_ascii=False)        # TOML has the same escapes


def cmd_detect(a, p) -> bool | None:
    from .detect import pcb_fields
    rep = _detect_files([Path(f) for f in a.files])
    print(f"{'option':<22} {'value':<16} {'from':<9} based on")
    for f in sorted(rep.findings, key=lambda f: (f.source == "default", f.key)):
        print(f"{f.key:<22} {str(f.value):<16} {f.source:<9} {f.note}")
    found = pcb_fields(rep)
    fields_ = dict(found)
    colors, unsold = replace_unsold(fields_, p)
    print_warnings([*colors, *unsold.values(), *rep.warnings])
    if rep.choices:
        print("\nNot in the files (JLC defaults; set them in the job if you want them):")
        for c in rep.choices:
            print(f"  - {c}")
    if a.qty is not None:
        fields_["qty"] = a.qty
    print("\n[pcb]")
    for k, v in fields_.items():
        if k == "via_in_pad":
            print(f"# via_in_pad = {v}   (vias inside SMD pads; consider via_covering = \"epoxy_filled\")")
            continue
        print(f"{k} = {_toml_val(found[k])}   # not sold: choose what you will order" if k in unsold else f"{k} = {_toml_val(v)}")
    if a.qty is not None:
        if "size" not in fields_:
            raise ValueError("No board dimensions detected. Set pcb.size or include the outline.")
        fields_.pop("via_in_pad", None)
        spec = PcbSpec.from_dict(fields_)
        q = quote_pcb(spec, p)
        for k, why in unsold.items():
            q.refuse(why, k)
        print()
        print_quote(pcb_title(spec), q, spec.qty * spec.boards_per_panel)
        return q.price is not None


def cmd_check(a, p) -> None:
    obs = C.load_observations(a.obs)
    if not obs:
        print("no filled-in observations found")
        return
    rows = C.residuals(obs, p)
    print(f"{'quote':<44} {'item':<14} {'jlc':>9} {'model':>9} {'err%':>7}")
    worst = 0.0
    for o, k, act, pred in rows:
        err = (pred - act) / act * 100 if act else (0.0 if pred == 0 else float("inf"))
        worst = max(worst, abs(err))
        flag = "  <--" if abs(err) > a.tol else ""
        print(f"{o.name[:44]:<44} {k:<14} {act:>9.2f} {pred:>9.2f} {err:>6.1f}%{flag}")
    print(f"\n{len(obs)} quotes, {len(rows)} numbers, loss {C.loss(obs, p):.5f}, worst {worst:.1f}%")


def cmd_calibrate(a, p) -> None:
    paths = P.match(P.plain(a.params), a.fit)      # without JLC3DP's catalogue: that is read, not fitted
    if not paths:
        sys.exit(f"no numeric params match {a.fit}")
    kinds = {k.startswith("printing.") for k in paths}      # board rates don't change print quotes, nor the other way round
    obs = [o for o in C.load_observations(a.obs) if (o.kind == "print") in kinds]
    if not obs:
        sys.exit("no filled-in observations found")
    n_numbers = sum(len(o.observed) for o in obs)
    print(f"fitting {len(paths)} params on {len(obs)} quotes ({n_numbers} numbers)...")
    if n_numbers < 2 * len(paths):
        print("  ! fewer than 2 numbers per param: the fit will be underdetermined; add more quotes")
    _, values, before, after = C.fit(obs, p, paths)
    for k in paths:
        print(f"  {k:<44} {P.get(p, k):>10.4g} -> {values[k]:>10.4g}")
    print(f"loss {before:.5f} -> {after:.5f}")
    if a.write:
        doc = P.load(a.params)
        for k, v in values.items():
            P.set_(doc, k, v)
        P.save(doc, a.params)
        print(f"wrote {a.params}")
    else:
        print("(dry run; pass --write to save)")


def cmd_bom(a, p) -> None:
    db = _db(a)
    try:
        st = B.analyze(a.bom, a.boards, p, db, a.cpl, pads_by_ref=_pads(a.design, a.gerbers), gerbers=a.gerbers)
    finally:
        db.save()
    print_bom(st)
    print(f"SMT joints/board {st.smt_joints}, THT joints/board {st.tht_joints}, sides {st.sides}")
    print(f"unique: {st.unique_basic} basic, {st.unique_extended} extended, {st.unique_preferred} preferred")
    print(f"parts cost for {a.boards} boards: ${st.parts_cost:.2f}")


def cmd_materials(a, p) -> None:
    printing = p["printing"]
    if a.json:
        print(json.dumps(catalogue(p)))
        return
    print(f"JLC3DP materials, read from {printing['source']} on {printing['read']}")
    for key, m in printing["materials"].items():
        lead = m["lead"]["standard"]
        print(f"\n{key}  ({printing['technologies'][m['technology']]})  ${lead['per_gram']:g}/g, at least "
              f"${lead['minimum']:g} a piece, {lead['hours'] / 24:g} days, up to {mm(m['max_mm'])}")
        for color, c in m["colors"].items():
            shown = [look + " (preselected)" * (kind == c["preselected"]) for kind, options in c["finishes"].items()
                     for look in ([f"{kind}/{o}" for o in options] or [kind])]
            print(f"  {color}: {', '.join(shown) or 'no finishes'}{', threaded inserts' if c['inserts'] else ''}")


def cmd_parts(a, p) -> None:
    db = _db(a)
    for code in a.codes:
        info = db.get(code)
        if info is None:
            print(f"{code}: not cached / not an LCSC number")
            continue
        joints, guessed = info.joints()
        print(f"{info.lcsc}  {info.type or '?'}  {info.mfr}  [{info.package}]  {'THT' if info.tht else 'SMT'}  "
              f"{joints}{'?' if guessed else ''} joints  stock {info.stock}  moq {info.moq}")
        print(f"   {info.description}")
        ladder = "  ".join(f"{int(q)}+: ${pr:g}" for q, pr in info.ladder)
        print(f"   LCSC {ladder or '-'}   JLC ${info.jlc_price}")
        for e in info.errors:
            print(f"   ! {e}")
    db.save()


def cmd_report(a, p) -> bool:
    from .reports import agent_report
    return agent_report(a, p)["status"] == "estimated"


def cmd_web(a, p) -> None:
    from .web import serve
    serve(p, a.port)


def cmd_probe(a, p) -> None:
    print(probe.pcb_plan(a.layers))


def cmd_boards(a, p) -> None:
    from .boards import generate
    files = generate(Path(a.out), a.layers, a.only)
    print(f"wrote {sum(f.suffix == '.zip' for f in files)} gerber zips under {a.out}/")
    for f in files:
        if f.name.startswith("plan-"):
            print(f"  plan: {f}")
    print("Fill in a plan, then move it to observations/ and run `jlcq check`.")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="jlcq", description="Offline estimator for JLCPCB boards, their assembly and JLC3DP 3D prints")
    ap.add_argument("--params", type=Path, default=P.DEFAULT_PARAMS, help="params file (default: the one in the package)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("report", help="analyze production files and return a self-contained HTML report plus JSON")
    s.add_argument("board", help="Gerber ZIP or KiCad design")
    s.add_argument("--bom")
    s.add_argument("--cpl")
    s.add_argument("--lookup", action="store_true", help="look up uncached component codes online")
    s.add_argument("-q", "--qty", type=int, default=5)
    s.add_argument("-o", "--output", type=_html, help="HTML destination, default <board>.quote.html")

    s = sub.add_parser("web", help="local interactive quote workspace")
    s.add_argument("--port", type=int, default=8765)

    s = sub.add_parser("pcb", help="quote a bare PCB from flags")
    s.add_argument("-s", "--set", action="append", metavar="KEY=VAL",
                   help="PcbSpec field, e.g. -s layers=4 -s size=80x60 -s finish=enig")
    s.add_argument("-q", "--qty", type=_numbers, help="qty or comma list for a price-break table")

    s = sub.add_parser("quote", help="quote an order file (boards, their assembly, 3D prints) or a board's production files")
    s.add_argument("job", help="job TOML, Gerber zip/folder or .kicad_pcb")
    s.add_argument("--bom", help="production BOM CSV for a direct board quote")
    s.add_argument("--cpl", help="component placement CSV for a direct board quote")
    s.add_argument("-s", "--set", action="append", metavar="SECTION.KEY=VAL", help="override, e.g. pcba.tier=standard")
    s.add_argument("-q", "--qty", type=_numbers, help="qty or comma list for a price-break table")

    s = sub.add_parser("print", help="quote 3D printed parts (JLC3DP) from model files or plain numbers")
    s.add_argument("files", nargs="*", help="STL, STEP, OBJ or 3MF files; without any, set volume_cm3, size and area_cm2")
    s.add_argument("-s", "--set", action="append", metavar="KEY=VAL",
                   help="PrintSpec field for every part, e.g. -s material=pa12-hp -s finish=dyeing -s build=expedited")
    s.add_argument("-q", "--qty", type=_numbers, help="pieces of each part, or a comma list for a price-break table")
    s.add_argument("--compare", action="store_true", help="price the part in every material")

    s = sub.add_parser("materials", help="list JLC3DP's materials, colours and finishes")
    s.add_argument("--json", action="store_true", help="print the whole catalogue as JSON")

    s = sub.add_parser("bom", help="analyze a BOM CSV")
    s.add_argument("bom")
    s.add_argument("-n", "--boards", type=int, default=5)
    s.add_argument("--cpl", help="placement file, to find bottom-side parts")
    s.add_argument("--gerbers", help="gerber zip or folder, to count each part's pads")
    s.add_argument("--design", help=".kicad_pcb file, to count each part's pads (wins over --gerbers)")

    s = sub.add_parser("detect", help="read the PCB order options a board needs from its .kicad_pcb and/or gerbers")
    s.add_argument("files", nargs="+", help=".kicad_pcb, gerber zip or folder, .gbrjob")
    s.add_argument("-q", "--qty", type=int, help="also quote this many boards")

    s = sub.add_parser("parts", help="look up LCSC parts (price ladder, JLC type), caching them")
    s.add_argument("codes", nargs="+")

    s = sub.add_parser("check", help="model vs recorded JLC quotes")
    s.add_argument("obs", nargs="*", default=["observations"])
    s.add_argument("--tol", type=float, default=5.0, help="flag errors above this %%")

    s = sub.add_parser("calibrate", help="fit params to recorded quotes")
    s.add_argument("obs", nargs="*", default=["observations"])
    s.add_argument("-f", "--fit", action="append", required=True,
                   help="param glob, e.g. 'pcb.layers.2.regimes.*.rate' (repeatable)")
    s.add_argument("--write", action="store_true", help="save fitted values to the params file")

    s = sub.add_parser("probe", help="print a bare-PCB probe plan (no gerbers) to fill in from JLC's quote form")
    s.add_argument("--layers", type=int, default=2)

    s = sub.add_parser("boards", help="generate probe boards (gerber zips, BOM/CPL) + plans to upload to JLC")
    s.add_argument("-o", "--out", default="probe-boards")
    s.add_argument("--layers", type=_numbers, default=[1, 2, 4], help="layer counts for bare-PCB probes, default 1,2,4")
    s.add_argument("--only", choices=["all", "pcb", "pcba"], default="all")

    for name in ("pcb", "quote", "print"):
        sp = sub.choices[name]
        sp.add_argument("--json", action="store_true", help="print the result as JSON")
        sp.add_argument("--html", type=_html, metavar="FILE", help="also write the result as a web page that needs no server")
        if name != "print":
            sp.set_defaults(to=None, compare=False)
        if name != "pcb":
            sp.add_argument("--to", metavar="COUNTRY", help="also estimate the delivery of printed parts, e.g. US")

    for name in ("quote", "bom", "parts"):
        sp = sub.choices[name]
        sp.add_argument("--offline", action="store_true", help="use only cached part data")
        sp.add_argument("--refresh", action="store_true", help="re-fetch part data even if cached")

    a = ap.parse_args(argv)
    try:
        complete = globals()["cmd_" + a.cmd](a, P.rates(a.params))
    except FileNotFoundError as e:
        sys.exit(f"error: file not found: {e.filename}")
    except (ValueError, OSError, zipfile.BadZipFile) as e:
        sys.exit(f"error: {e}")
    if complete is False:
        sys.exit(NO_PRICE)


if __name__ == "__main__":
    main()
