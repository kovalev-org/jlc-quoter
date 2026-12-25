"""Compare the model with real JLC quotes and fit parameters to them.

Observation files (observations/*.toml) hold any number of quotes:

    [[quote]]
    name = "2L 100x100 q30"
    date = "2026-12-07"
    kind = "pcb"                 # pcb | pcba | print
    [quote.spec]                 # PcbSpec fields (pcb), {pcb = {...}, pcba = {...}} (pcba) or PrintSpec fields (print)
    layers = 2
    size = "100x100"
    qty = 30
    [quote.observed]             # JLC's numbers: total and/or any line-item keys, for prints also the build `hours`
    total = 7.9
    board = 7.9

Quotes whose observed values are all missing/NaN are skipped (unfilled probe templates).
"""

from __future__ import annotations

import copy
import math
import tomllib
from dataclasses import dataclass
from pathlib import Path

from . import params as P
from .model import PcbaSpec, PcbSpec, Quote, pcba_defaults_from_pcb, quote_pcb, quote_pcba
from .printing import PrintSpec, quote_print


@dataclass
class Obs:
    name: str
    kind: str
    spec: dict
    observed: dict[str, float]
    source: str
    date: str = ""


def load_observations(paths: list[str | Path]) -> list[Obs]:
    files: list[Path] = []
    for p in paths:
        p = Path(p)
        if not p.exists():
            raise ValueError(f"{p} not found. The recorded quotes are in the project's repository: "
                             "git clone -b patched https://github.com/kovalev-org/jlc-quoter")
        files.extend(sorted(p.glob("*.toml")) if p.is_dir() else [p])
    out: list[Obs] = []
    for f in files:
        data = tomllib.loads(f.read_text())
        for q in data.get("quote", []):
            observed = {
                k: float(v) for k, v in q.get("observed", {}).items()
                if isinstance(v, (int, float)) and not math.isnan(float(v))
            }
            if observed:
                out.append(Obs(q.get("name", "?"), q.get("kind", "pcb"), q["spec"], observed, f.name,
                               str(q.get("date", ""))))
    return out


def predict(o: Obs, p: dict) -> Quote:
    p = P.as_of(p, o.date)
    if o.kind == "pcb":
        return quote_pcb(PcbSpec.from_dict(o.spec), p)
    if o.kind == "pcba":
        # Assembly lines keep their keys; the board's own quote is added as "pcb.<key>".
        pcb = PcbSpec.from_dict({"flying_probe": True, **o.spec.get("pcb", {})})
        return quote_pcba(PcbaSpec.from_dict(pcba_defaults_from_pcb(o.spec["pcba"], pcb)), p)
    if o.kind == "print":
        q = quote_print(PrintSpec.from_dict(o.spec), p)
        if q.refused:
            raise ValueError(f"{o.name}: {'; '.join(q.refused.values())}")
        return q
    raise ValueError(f"unknown kind {o.kind!r}")


def predict_items(o: Obs, p: dict) -> dict[str, float]:
    q = predict(o, p)
    items = q.items()
    if o.kind == "print":
        items["hours"] = q.hours
    if o.kind == "pcba" and any(k.startswith("pcb.") for k in o.observed):
        pcb = PcbSpec.from_dict({"flying_probe": True, "auto_confirm_file": False, **o.spec.get("pcb", {})})
        items.update({f"pcb.{k}": v for k, v in quote_pcb(pcb, P.as_of(p, o.date)).items().items()})
    return items


def residuals(obs: list[Obs], p: dict) -> list[tuple[Obs, str, float, float]]:
    rows = []
    rates = {day: P.as_of(p, day) for day in {o.date for o in obs}}
    for o in obs:
        items = predict_items(o, rates[o.date])
        for k, v in o.observed.items():
            rows.append((o, k, v, round(items.get(k, 0.0), 3)))   # JLC keeps SMT joints at 0.001
    return rows


def loss(obs: list[Obs], p: dict) -> float:
    rs = residuals(obs, p)
    if not rs:
        return 0.0
    # Log error on (value + $0.50): relative for big numbers, absolute-ish for tiny ones.
    return sum((math.log(pred + 0.5) - math.log(act + 0.5)) ** 2 for _, _, act, pred in rs) / len(rs)


def nelder_mead(f, x0: list[float], step: list[float], iters: int = 4000, tol: float = 1e-10):
    n = len(x0)
    pts = [list(x0)] + [[x0[j] + (step[j] if i == j else 0.0) for j in range(n)] for i in range(n)]
    vals = [f(x) for x in pts]
    for _ in range(iters):
        order = sorted(range(n + 1), key=lambda i: vals[i])
        pts = [pts[i] for i in order]
        vals = [vals[i] for i in order]
        if abs(vals[-1] - vals[0]) < tol:
            break
        cen = [sum(pts[i][j] for i in range(n)) / n for j in range(n)]
        refl = [cen[j] + (cen[j] - pts[-1][j]) for j in range(n)]
        fr = f(refl)
        if fr < vals[0]:
            exp = [cen[j] + 2 * (cen[j] - pts[-1][j]) for j in range(n)]
            fe = f(exp)
            pts[-1], vals[-1] = (exp, fe) if fe < fr else (refl, fr)
        elif fr < vals[-2]:
            pts[-1], vals[-1] = refl, fr
        else:
            con = [cen[j] + 0.5 * (pts[-1][j] - cen[j]) for j in range(n)]
            fc = f(con)
            if fc < vals[-1]:
                pts[-1], vals[-1] = con, fc
            else:
                for i in range(1, n + 1):
                    pts[i] = [pts[0][j] + 0.5 * (pts[i][j] - pts[0][j]) for j in range(n)]
                    vals[i] = f(pts[i])
    best = min(range(n + 1), key=lambda i: vals[i])
    return pts[best], vals[best]


def fit(obs: list[Obs], p: dict, paths: list[str], restarts: int = 3) -> tuple[dict, dict[str, float], float, float]:
    """Fit the numeric params at `paths` (all kept >= 0). Returns (new params, values, loss before, loss after)."""
    work = copy.deepcopy(p)
    x = [float(P.get(work, k)) for k in paths]

    def f(xs: list[float]) -> float:
        for k, v in zip(paths, xs):
            P.set_(work, k, abs(v))
        try:
            return loss(obs, work)
        except (ValueError, ZeroDivisionError):
            return 1e9

    before = f(x)
    best_x, best = x, before
    for _ in range(restarts):  # restart from the best point to escape simplex collapse
        step = [max(abs(v) * 0.25, 0.5) for v in best_x]
        best_x, best = nelder_mead(f, best_x, step)
    f(best_x)
    values = {k: float(f"{abs(v):.8g}") for k, v in zip(paths, best_x)}
    return work, values, before, best
