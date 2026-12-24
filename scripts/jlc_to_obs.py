"""Convert raw JLC quote-page results (JSON captured from the quote form's price
response, `orderCountTolls`) into an observations TOML file.

Input: JSON list of {"sp": {layers, size, qty, finish?, ...extra spec}, "r": {echo, m, total}}.
Usage: uv run python scripts/jlc_to_obs.py raw-2026-12-08.json observations/out.toml [2026-12-08]
The capture date comes from the file name unless given. The option sweep of 2026-12-11
(a dict with "res") has another layout and isn't supported.
"""
import json
import re
import sys

FINISH = {"HASL(with lead)": "hasl_leaded", "LeadFree HASL-RoHS": "hasl_lead_free",
          "ENIG-RoHS": "enig", "OSP": "osp"}
# orderCountTolls key -> jlcq line key
KEYS = {"projectMoney": "engineering", "stencilMoney": "board", "specialMoney": "board",
        "edgeGrindingMoney": "edge_rounding", "fillMoney": "film", "testsMoney": "etest",
        "bigBoardMoney": "big_board", "viaCoveringMoney": "opt.via_covering",
        "svc.CPF": "opt.confirm_production_file", "adornPutMoney": "opt.finish",
        "cuprumThicknessMoney": "opt.outer_copper_oz", "svc.VAPG": "opt.via_plating"}
AUTO_CONFIRM_ABOVE = 300      # JLC adds svc.CPF by itself above this total
# Not part of the PCB price we model: build-time upgrades left selected by the form.
EXCLUDE = {"achieveMoney"}
VIA = {"Tented": "tented", "Untented": "untented", "Plugged": "plugged",
       "Epoxy Filled & Capped": "epoxy_filled"}


def toml_val(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, str):
        return json.dumps(v)
    return repr(v)


def main(src, dst, day=None):
    rows = json.load(open(src))
    if not isinstance(rows, list):
        sys.exit(f"{src}: expected a list of quote-page captures")
    if day is None:
        found = re.search(r"\d{4}-\d\d-\d\d", src)
        if not found:
            sys.exit("give the capture date as the third argument")
        day = found.group()
    out = [f"# Captured from cart.jlcpcb.com/quote (logged in, web price, USD) on {day}.", ""]
    skipped = 0
    seen = set()
    for row in rows:
        sp, r = row["sp"], row.get("r")
        if not r:
            skipped += 1
            continue
        L, size, qty, fin = r["echo"][0], r["echo"][1], r["echo"][2], r["echo"][3]
        if (L, size, qty) != (sp["layers"], sp["size"], sp["qty"]) or (sp.get("finish") and fin != sp["finish"]):
            print("echo mismatch, skipped:", sp, r["echo"], file=sys.stderr)
            skipped += 1
            continue
        spec = {"layers": L, "size": size, "qty": qty, "finish": FINISH.get(fin, fin)}
        via = r.get("via") or {"1": "Tented", "3": "Plugged"}.get(str(r["echo"][7]), "")
        if via and via not in VIA:
            print("unknown via covering, skipped:", sp, via, file=sys.stderr)
            skipped += 1
            continue
        if L != 4 and VIA.get(via, "tented") != "tented":     # 4L: JLC forces plugged at no charge
            spec["via_covering"] = VIA[via]
        if sp.get("opt"):
            k, v = sp["opt"]
            spec[k] = v
        key = json.dumps(spec, sort_keys=True)
        if key in seen:
            skipped += 1
            continue
        seen.add(key)
        m = r["m"]
        excl = set(EXCLUDE)
        if spec.get("via_covering") not in ("epoxy_filled", "copper_paste_filled"):
            excl.add("svc.VAPG")          # via-plating service left selected from an earlier probe
        rest = r["total"] - sum(m.get(k, 0) for k in excl | {"svc.CPF"})
        if m.get("svc.CPF") and rest <= AUTO_CONFIRM_ABOVE:
            excl.add("svc.CPF")           # only the excluded lines lifted the order over the limit
        obs = {"total": round(r["total"] - sum(m.get(k, 0) for k in excl), 2)}
        if "thickness" in spec:
            excl.add("projectMoney")      # JLC puts the thickness surcharge into the engineering fee
        for k, v in m.items():
            if k in KEYS and k not in excl:
                obs[KEYS[k]] = round(obs.get(KEYS[k], 0) + v, 2)
        extra = {k: v for k, v in m.items() if k not in KEYS and k not in
                 ("dummyMoney", "originalMoney", "specialDummyMoney", "specialFlag", "originStencilMoney")}
        tags = [f"{k}={v}" for k, v in spec.items() if k not in ("layers", "size", "qty", "finish")]
        if spec["finish"] != "hasl_leaded":
            tags.insert(0, spec["finish"])
        name = sp.get("name") or " ".join([f"{L}L {size} q{qty}", *tags])
        out += ["[[quote]]", f"name = {json.dumps(name)}", f'date = "{day}"',
                'kind = "pcb"', "[quote.spec]"]
        out += [f"{k} = {toml_val(v)}" for k, v in spec.items()]
        out += ["[quote.observed]"] + [f"{json.dumps(k) if '.' in k else k} = {v}" for k, v in obs.items()]
        if extra:
            out.append(f"# other JLC fields: {json.dumps(extra)}")
        if "specialDummyMoney" in m:
            out.append(f"# promo; JLC desktop-app price would be {m['specialDummyMoney']}")
        out.append("")
    open(dst, "w").write("\n".join(out))
    print(f"wrote {len(rows) - skipped} quotes to {dst} ({skipped} skipped)")


if __name__ == "__main__":
    main(*sys.argv[1:])
