"""jlcq command line."""

from __future__ import annotations

import argparse
import sys
import tomllib
import zipfile
from pathlib import Path

from . import bom as B
from . import calibrate as C
from . import params as P
from . import probe
from .parts import PartDB
from .model import PcbSpec, Quote, quote_pcb
from .jobs import _job_quotes, _detect_files, _pads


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


def _qtys(s: str | None) -> list[int] | None:
    return [int(x) for x in s.split(",")] if s else None


def print_quote(title: str, q: Quote, per: int | None = None, unit: str = "board") -> None:
    print(f"== {title}")
    for l in q.lines:
        note = f"  ({l.note})" if l.note else ""
        print(f"  {l.label:<34} {l.amount:>10.2f}  [{l.key}]{note}")
    each = f"   ${q.total / per:.4f}/{unit}" if per else ""
    print(f"  {'TOTAL':<34} {q.total:>10.2f}{each}")
    print_warnings(q.warnings)


def print_warnings(warnings: list[str]) -> None:
    for w in dict.fromkeys(warnings):
        print(f"  ! {w}")


# ---------------------------------------------------------------------------

def cmd_pcb(a, p) -> None:
    base = _sets(a.set)
    qtys = _qtys(a.qty) or [base.get("qty", 5)]
    if len(qtys) == 1:
        spec = PcbSpec.from_dict({**base, "qty": qtys[0]})
        print_quote(_pcb_title(spec), quote_pcb(spec, p), spec.qty * spec.boards_per_panel)
        return
    print(f"{'qty':>6} {'total':>10} {'per board':>10}")
    warnings = []
    for q in qtys:
        spec = PcbSpec.from_dict({**base, "qty": q})
        quote = quote_pcb(spec, p)
        print(f"{q:>6} {quote.total:>10.2f} {quote.total / (q * spec.boards_per_panel):>10.4f}")
        warnings += quote.warnings
    print_warnings(warnings)


def _pcb_title(s: PcbSpec) -> str:
    if s.panel == "customer" and s.boards_per_panel == 1:
        return f"PCB {s.layers}L {s.qty} customer panels ({s.unit_w_mm:g}x{s.unit_h_mm:g}mm)"
    if s.panel == "none":
        return f"PCB {s.layers}L {s.width_mm:g}x{s.height_mm:g}mm x{s.qty}"
    return (f"PCB {s.layers}L {s.qty} panels of {s.panel_x}x{s.panel_y} "
            f"({s.unit_w_mm:g}x{s.unit_h_mm:g}mm, {s.qty * s.boards_per_panel} boards)")


def _db(a) -> PartDB:
    return PartDB(offline=getattr(a, "offline", False), refresh=getattr(a, "refresh", False))


def print_bom(st: B.BomStats) -> None:
    print(f"  {'part':<10} {'type':<9} {'mnt':<3} {'/bd':>4} {'jts':>4} {'buy':>6} {'unit $':>9} {'cost $':>9} src  joints via  description")
    for l in st.lines:
        print(f"  {l.part[:10]:<10} {l.type:<9} {l.mount:<3} {l.per_board:>4} {l.joints:>4} {l.buy:>6} "
              f"{l.unit:>9.4f} {l.cost:>9.2f} {l.price_from:<4} {l.joints_from:<11} {l.desc[:40]}")
    for w in st.warnings:
        print(f"  ! {w}")


def cmd_quote(a, p) -> None:
    db = _db(a)
    try:
        _quote(a, p, db)
    finally:
        db.save()      # what was looked up stays, even when the BOM has an error


def _quote(a, p, db) -> None:
    path = Path(a.job)
    if path.suffix.lower() == ".toml":
        if a.bom or a.cpl:
            raise ValueError("Set bom and cpl in the job or supply a Gerber zip/folder directly")
        job = tomllib.loads(path.read_text())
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
    over = _sets(a.set)
    for k, v in over.items():
        sect, _, key = k.partition(".")
        if sect not in ("pcb", "pcba") or not key:
            raise ValueError(f"expected pcb.FIELD or pcba.FIELD, got {k}")
        job.setdefault(sect, {})[key] = v
    qtys = _qtys(a.qty)
    if not qtys or len(qtys) == 1:
        pcb, pq, aq, stats = _job_quotes(job, path.parent, p, qtys[0] if qtys else None, db)
        unit = "panel" if pcb.panel == "customer" and pcb.boards_per_panel == 1 else "board"
        print_quote(_pcb_title(pcb), pq, pcb.qty * pcb.boards_per_panel, unit)
        total = pq.total
        if aq:
            n = job["pcba"].get("qty", pcb.qty * pcb.boards_per_panel) if not qtys else qtys[0]
            if stats:
                print()
                print_bom(stats)
                print(f"\n  BOM: {stats.smt_joints} SMT + {stats.tht_joints} THT joints/{unit}, "
                      f"{stats.unique_basic} basic / {stats.unique_extended} extended / "
                      f"{stats.unique_preferred} preferred unique, {stats.sides} side(s)")
            print()
            print_quote(f"Assembly ({aq.tier}) x{n}", aq, n, unit)
            total += aq.total
            label = "PARTIAL TOTAL, UNPRICED PARTS" if stats and stats.incomplete else "ORDER TOTAL"
            print(f"\n== {label} (excl. shipping/tax) {total:.2f}   ${total / n:.4f}/{unit}")
            missing = [l.part for l in stats.lines if not l.in_library] if stats else []
            if missing:
                print(f"  ! Not in JLC's assembly library according to jlcsearch: {', '.join(missing)}. JLC may refuse "
                      "to place them. Check them on the order form before relying on this total.")
        return
    print(f"{'qty':>6} {'pcb':>10} {'assembly':>10} {'(parts)':>10} {'total':>10} {'per unit':>10}  tier / unit")
    cache, warnings = {}, []
    for q in qtys:
        try:
            pcb, pq, aq, stats = _job_quotes(job, path.parent, p, q, db, cache=cache)
        except ValueError as e:
            print(f"{q:>6}  n/a: {e}")
            continue
        warnings += pq.warnings + (stats.warnings if stats else []) + (aq.warnings if aq else [])
        if stats and stats.incomplete:
            print(f"{q:>6}  incomplete: missing component prices")
            continue
        at = aq.total if aq else 0.0
        parts = aq.items().get("parts", 0.0) if aq else 0.0
        divisor = q if aq else q * pcb.boards_per_panel
        tier = aq.tier if aq else "-"
        unit = "panel" if pcb.panel == "customer" and pcb.boards_per_panel == 1 else "board"
        print(f"{q:>6} {pq.total:>10.2f} {at:>10.2f} {parts:>10.2f} {pq.total + at:>10.2f} "
              f"{(pq.total + at) / divisor:>10.4f}  {tier} / {unit}")
    print_warnings(warnings)


def _toml_val(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return f"{v:g}" if isinstance(v, float) else str(v)
    return f'"{v}"'


def cmd_detect(a, p) -> None:
    from .detect import pcb_fields
    rep = _detect_files([Path(f) for f in a.files])
    print(f"{'option':<22} {'value':<16} {'from':<9} based on")
    for f in sorted(rep.findings, key=lambda f: (f.source == "default", f.key)):
        print(f"{f.key:<22} {str(f.value):<16} {f.source:<9} {f.note}")
    for w in rep.warnings:
        print(f"  ! {w}")
    if rep.choices:
        print("\nNot in the files (JLC defaults; set them in the job if you want them):")
        for c in rep.choices:
            print(f"  - {c}")
    fields_ = pcb_fields(rep)
    if a.qty:
        fields_["qty"] = int(a.qty)
    print("\n[pcb]")
    for k, v in fields_.items():
        if k == "via_in_pad":
            print(f"# via_in_pad = {v}   (vias inside SMD pads; consider via_covering = \"epoxy_filled\")")
            continue
        print(f"{k} = {_toml_val(v)}")
    if a.qty:
        if "size" not in fields_:
            raise ValueError("No board dimensions detected. Set pcb.size or include the outline.")
        fields_.pop("via_in_pad", None)
        spec = PcbSpec.from_dict(fields_)
        print()
        print_quote(_pcb_title(spec), quote_pcb(spec, p), spec.qty * spec.boards_per_panel)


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


def cmd_calibrate(a, p, doc, params_path) -> None:
    obs = C.load_observations(a.obs)
    if not obs:
        sys.exit("no filled-in observations found")
    paths = P.match(p, a.fit)
    if not paths:
        sys.exit(f"no numeric params match {a.fit}")
    n_numbers = sum(len(o.observed) for o in obs)
    print(f"fitting {len(paths)} params on {len(obs)} quotes ({n_numbers} numbers)...")
    if n_numbers < 2 * len(paths):
        print("  ! fewer than 2 numbers per param: the fit will be underdetermined; add more quotes")
    _, values, before, after = C.fit(obs, p, paths)
    for k in paths:
        print(f"  {k:<44} {P.get(p, k):>10.4g} -> {values[k]:>10.4g}")
    print(f"loss {before:.5f} -> {after:.5f}")
    if a.write:
        for k, v in values.items():
            P.set_(doc, k, v)
        P.save(doc, params_path)
        print(f"wrote {params_path}")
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


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="jlcq", description="Offline JLCPCB PCB/PCBA cost estimator")
    ap.add_argument("--params", default=None, help="params file (default: repo params.toml)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("report", help="analyze production files and return a self-contained HTML report plus JSON")
    s.add_argument("board", help="Gerber ZIP or KiCad design")
    s.add_argument("--bom")
    s.add_argument("--cpl")
    s.add_argument("--lookup", action="store_true", help="look up uncached component codes online")
    s.add_argument("-q", "--qty", type=int, default=5)
    s.add_argument("-o", "--output", help="HTML destination, default <board>.quote.html")

    s = sub.add_parser("web", help="local interactive quote workspace")
    s.add_argument("--port", type=int, default=8765)

    s = sub.add_parser("pcb", help="quote a bare PCB from flags")
    s.add_argument("-s", "--set", action="append", metavar="KEY=VAL",
                   help="PcbSpec field, e.g. -s layers=4 -s size=80x60 -s finish=enig")
    s.add_argument("-q", "--qty", help="qty or comma list for a price-break table")

    s = sub.add_parser("quote", help="quote a job file (PCB + optional assembly + BOM)")
    s.add_argument("job", help="job TOML, Gerber zip/folder or .kicad_pcb")
    s.add_argument("--bom", help="production BOM CSV for a direct board quote")
    s.add_argument("--cpl", help="component placement CSV for a direct board quote")
    s.add_argument("-s", "--set", action="append", metavar="SECTION.KEY=VAL", help="override, e.g. pcba.tier=standard")
    s.add_argument("-q", "--qty", help="qty or comma list for a price-break table")

    s = sub.add_parser("bom", help="analyze a BOM CSV")
    s.add_argument("bom")
    s.add_argument("-n", "--boards", type=int, default=5)
    s.add_argument("--cpl", help="placement file, to find bottom-side parts")
    s.add_argument("--gerbers", help="gerber zip or folder, to count each part's pads")
    s.add_argument("--design", help=".kicad_pcb file, to count each part's pads (wins over --gerbers)")

    s = sub.add_parser("detect", help="read the PCB order options a board needs from its .kicad_pcb and/or gerbers")
    s.add_argument("files", nargs="+", help=".kicad_pcb, gerber zip or folder, .gbrjob")
    s.add_argument("-q", "--qty", help="also quote this many boards")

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
    s.add_argument("--layers", default="1,2,4", help="layer counts for bare-PCB probes")
    s.add_argument("--only", choices=["all", "pcb", "pcba"], default="all")

    for name in ("quote", "bom", "parts"):
        sp = sub.choices[name]
        sp.add_argument("--offline", action="store_true", help="use only cached part data")
        sp.add_argument("--refresh", action="store_true", help="re-fetch part data even if cached")

    a = ap.parse_args(argv)
    params_path = Path(a.params) if a.params else P.DEFAULT_PARAMS
    try:
        doc = P.load(params_path)
        p = P.plain(doc)
        if a.cmd == "report":
            from .reports import agent_report
            agent_report(a, p)
        elif a.cmd == "web":
            from .web import serve
            serve(p, a.port)
        elif a.cmd == "pcb":
            cmd_pcb(a, p)
        elif a.cmd == "quote":
            cmd_quote(a, p)
        elif a.cmd == "bom":
            cmd_bom(a, p)
        elif a.cmd == "parts":
            cmd_parts(a, p)
        elif a.cmd == "detect":
            cmd_detect(a, p)
        elif a.cmd == "check":
            cmd_check(a, p)
        elif a.cmd == "calibrate":
            cmd_calibrate(a, p, doc, params_path)
        elif a.cmd == "probe":
            print(probe.pcb_plan(a.layers))
        elif a.cmd == "boards":
            from .boards import generate
            files = generate(Path(a.out), [int(x) for x in a.layers.split(",")], a.only)
            zips = [f for f in files if f.suffix == ".zip"]
            plans = [f for f in files if f.name.startswith("plan-")]
            print(f"wrote {len(zips)} gerber zips under {a.out}/")
            for f in plans:
                print(f"  plan: {f}")
            print("Fill in a plan, then move it to observations/ and run `jlcq check`.")
    except (ValueError, OSError, zipfile.BadZipFile) as e:
        sys.exit(f"error: {e}")


if __name__ == "__main__":
    main()
