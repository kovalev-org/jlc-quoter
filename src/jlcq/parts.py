"""Part lookup: LCSC price ladders + JLC library type, cached on disk for offline use.

Sources (one request each per part, cached; refreshed after `ttl_days`, or on the next run if one failed):
  - LCSC product detail  -> price ladder (USD), stock, package, MOQ, pin count
  - jlcsearch (tscircuit's mirror of JLC's parts library) -> basic / preferred / extended,
    JLC's own unit price
  - JLC's part detail (cart.jlcpcb.com, public) -> JLC's price ladder, the spare parts JLC adds
    (lossNumber) and its minimum buy (leastNumber), X-ray flag, Standard-only flag, JLC stock
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass, field
from pathlib import Path

LCSC_URL = "https://wmsc.lcsc.com/ftps/wm/product/detail?productCode={code}"
JLC_URL = "https://jlcsearch.tscircuit.com/api/search?q={code}&limit=5"
JLC_DETAIL_URL = "https://cart.jlcpcb.com/shoppingCart/smtGood/getComponentDetail?componentCode={code}"
UA = "jlcq/0.1 (offline PCB cost estimator)"
PAUSE_S = 0.3   # between network requests; be polite


@dataclass
class PartInfo:
    lcsc: str
    mfr: str = ""
    description: str = ""
    package: str = ""
    type: str = ""                    # basic | preferred | extended | "" (unknown)
    ladder: list[list[float]] = field(default_factory=list)   # [[min_qty, usd], ...] from LCSC
    jlc_price: float | None = None    # JLC library unit price
    stock: int | None = None
    moq: int = 1
    pins: int | None = None           # from LCSC "Number of PINs" param, if present
    tht: bool = False
    # from JLC's part detail (None = not fetched / not listed)
    jlc_ladder: list[list[float]] = field(default_factory=list)   # [[min_qty, usd], ...]
    jlc_loss: int | None = None       # spare parts JLC adds to the order (lossNumber)
    jlc_least: int | None = None      # JLC's minimum buy when it adds spares (leastNumber)
    jlc_stock: int | None = None
    xray: bool = False                # JLC X-rays this part (Standard: X-ray fee per placement)
    std_only: bool = False            # componentProductType 2: Standard assembly only [guess]
    jlc_detail: bool = False          # JLC detail was fetched
    fetched_at: float = 0.0
    errors: list[str] = field(default_factory=list)

    def price(self, qty: int, source: str = "lcsc") -> float | None:
        if source == "jlc" and self.jlc_ladder:
            return _ladder(self.jlc_ladder, qty)
        if source == "jlc" and self.jlc_price is not None:
            return self.jlc_price
        if not self.ladder:
            return self.jlc_price
        return _ladder(self.ladder, qty)

    def joints(self) -> tuple[int, bool]:
        """(solder joints per placement, guessed?)"""
        if self.pins:
            # an exposed pad is soldered too: JLC counts SOP-8-EP as 9 pads [measured]
            ep = 1 if re.search(r"\bSO[A-Z]*-\d+-EP\b|[-_ ]EP\b|EXPOSED", f"{self.package} {self.description}".upper()) else 0
            return self.pins + ep, False
        n, guessed = guess_joints(self.package)
        if guessed and (m := re.search(r"(\d+)\s*(?:POS|PIN|P)\b", self.description.upper())):
            # FFC/FPC connectors have two soldered mounting tabs besides the contacts [measured: JLC
            # counts 8POS as 10 pads, 26POS as 28]
            tabs = 2 if re.search(r"\bFFC\b|\bFPC\b", self.description.upper()) else 0
            return int(m[1]) + tabs, True
        return n, guessed

    @property
    def in_library(self) -> bool:
        """False if jlcsearch doesn't list the part. JLC's order form refuses such a part ("removed from our
        assembly library") although its parts page still shows stock and prices [measured once]."""
        return not any(e.startswith("JLC library: not found") for e in self.errors)


def _ladder(ladder: list[list[float]], qty: int) -> float:
    price = ladder[0][1]                   # below the first break: first-break price
    for q, p in ladder:
        if qty >= q:
            price = p
    return price


LEADS = {"SOT23": 3, "SOT89": 3, "SOT323": 3, "SOT346": 3, "SOT523": 3, "SOT723": 3, "SC59": 3, "SC70": 3, "SOT223": 4,
         "SOT25": 5, "SOT353": 5, "SC88A": 5, "SOT26": 6, "SOT363": 6, "SOT563": 6, "SOT666": 6, "SC88": 6}


def guess_joints(package: str) -> tuple[int, bool]:
    pkg = (package or "").upper().rpartition(":")[2]      # KiCad: "LED_SMD:LED_0603_1608Metric"
    if m := re.match(r"^(?:0201|0402|0603|0805|1206)X([2-8])(?![.\d])", pkg):   # 0603x4: array of 4 resistors
        return 2 * int(m[1]), False
    if re.match(r"^((LED[-_]?)?(0201|0402|0603|0805|1206|1210|1812|2010|2512)|SOD|SMA|SMB|SMC|DO-)", pkg):
        return 2, False
    if (m := re.match(r"(SOT|SC)-?(88A|\d+)(?:-(\d+))?", pkg)) and (n := LEADS.get(m[1] + m[2])):
        return max(n, int(m[3] or 0)), False           # SOT-23-5, but also Nexperia's SOT353-1
    # rows x columns: "HDR-1x4-2.54" is 4 pads [measured], "PinHeader_2x05_P2.54mm" 10; not "SOCKET_10x12mm"
    if m := re.search(r"(?:HDR|HEADER|SOCKET).*?(?<![\d.])(\d{1,2})X(\d{1,2})(?![\d.]*MM)", pkg):
        return int(m[1]) * int(m[2]), "-1MP" in pkg      # KiCad's "-1MP": mounting pads, not counted here
    if m := re.search(r"(?:QFN|DFN|LGA|BGA|QFP|SOP|SOIC|TSSOP|MSOP|SSOP|ESOP|HTSSOP|SON|LQFN|WSON|DIP|SIP|HDR|PIN)[A-Z]*-(\d+)", pkg):
        n = int(m[1])
        if re.search(r"QFN|DFN|LQFN|SON|ESOP|HTSSOP|WSON|-1?EP(?![A-Z])", pkg):
            n += 1                         # exposed pad
        return n, False
    if re.match(r"^(TO-?220|TO-?252|TO-?263|TO-?247|TO-?92|DPAK|D2PAK)", pkg):
        return 3, True
    if re.match(r"^CASE-[A-Z]", pkg):          # tantalum case codes (CASE-A-3216-18)
        return 2, False
    # an explicit pin count: "SMD-4P", "SMD3528-4P", "HDR-2X5"
    if m := re.search(r"(\d+)P\b", pkg):
        return int(m[1]), True
    if m := re.search(r"-(\d{1,2})$", pkg):    # a short trailing count only, not "-3216" or "-220"
        return int(m[1]), True
    return 2, True


# ---------------------------------------------------------------------------

def _get_json(url: str, timeout: float = 20) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def fetch(code: str) -> PartInfo:
    code = code.strip().upper()
    info = PartInfo(lcsc=code, fetched_at=time.time())
    try:
        res = _get_json(LCSC_URL.format(code=urllib.parse.quote(code))).get("result")
        if res:
            info.mfr = res.get("productModel") or ""
            info.description = res.get("productNameEn") or ""
            info.package = res.get("encapStandard") or ""
            info.ladder = [[int(p["ladder"]), float(p["usdPrice"])] for p in res.get("productPriceList") or []]
            info.stock = res.get("stockNumber")
            info.moq = int(res.get("minBuyNumber") or 1)
            for prm in res.get("paramVOList") or []:
                if (prm.get("paramNameEn") or "").lower() == "number of pins":
                    if m := re.match(r"(\d+)", prm.get("paramValueEn") or ""):
                        info.pins = int(m[1])
            info.tht = "through hole" in info.package.lower()
        else:
            info.errors.append("LCSC: not found")
    except Exception as e:  # network, JSON, schema
        info.errors.append(f"LCSC: {e}")
    time.sleep(PAUSE_S)
    try:
        num = int(code.lstrip("C"))
        comps = _get_json(JLC_URL.format(code=urllib.parse.quote(code))).get("components") or []
        hit = next((c for c in comps if c.get("lcsc") == num), None)
        if hit:
            info.type = "basic" if hit.get("is_basic") else "preferred" if hit.get("is_preferred") else "extended"
            info.jlc_price = hit.get("price")
            info.package = info.package or hit.get("package") or ""
            info.mfr = info.mfr or hit.get("mfr") or ""
            info.description = info.description or hit.get("description") or ""
            if (hit.get("package") or "").lower().startswith("plugin"):
                info.tht = True
        else:
            info.errors.append("JLC library: not found (JLC may refuse it in assembly)")
    except Exception as e:
        info.errors.append(f"JLC library: {e}")
    time.sleep(PAUSE_S)
    try:
        req = urllib.request.Request(JLC_DETAIL_URL.format(code=urllib.parse.quote(code)),
                                     headers={"User-Agent": "Mozilla/5.0 (jlcq)", "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=20) as r:
            d = json.loads(r.read().decode()).get("data")
        if d:
            _apply_detail(info, d)
    except Exception as e:
        info.errors.append(f"JLC detail: {e}")
    time.sleep(PAUSE_S)
    return info


def _apply_detail(info: PartInfo, d: dict) -> None:
    info.jlc_detail = True
    info.jlc_ladder = sorted([int(p["startNumber"]), float(p["productPrice"])]
                             for p in d.get("prices") or [] if p.get("productPrice") is not None)
    if info.jlc_ladder:
        info.jlc_price = info.jlc_ladder[0][1]
    elif d.get("initialPrice") is not None:
        info.jlc_price = float(d["initialPrice"])
    info.jlc_loss = int(d.get("lossNumber") or 0)
    info.jlc_least = int(d.get("leastNumber") or 0)
    info.jlc_stock = d.get("stockCount")
    info.xray = bool(d.get("xrayFlag"))
    info.std_only = d.get("componentProductType") == 2
    lib = d.get("componentLibraryType")
    if not info.type and lib in ("base", "expand"):
        info.type = "basic" if lib == "base" else "extended"
    if (d.get("assemblyProcess") or "").upper() == "THT":
        info.tht = True
    info.package = info.package or d.get("componentSpecificationEn") or ""
    info.description = info.description or d.get("describe") or ""


# When a source doesn't answer, the fields it decides stay as cached, and those it can also fill do if no other did.
SOURCES = {
    "LCSC": (("mfr", "description", "package", "ladder", "stock", "moq", "pins"), ("tht",)),
    "JLC library": (("type",), ("mfr", "description", "package", "tht", "jlc_price")),
    "JLC detail": (("jlc_ladder", "jlc_loss", "jlc_least", "jlc_stock", "xray", "std_only", "jlc_detail"),
                   ("description", "package", "tht", "type", "jlc_price")),
}


def _unanswered(errors: list[str]) -> dict[str, str]:
    """{source: error}, without 'not found', which is an answer."""
    return {e.partition(": ")[0]: e for e in errors if not e.partition(": ")[2].startswith("not found")}


def _keep_cached(info: PartInfo, cached: dict) -> list[str]:
    """Fill what the failed sources didn't deliver from the cached entry. Returns the errors of those
    that had answered before: their data stays in use, with its date."""
    failed, never = _unanswered(info.errors), _unanswered(cached.get("errors", []))
    for source in failed:
        own, shared = SOURCES[source]
        for k in own + tuple(k for k in shared if not getattr(info, k)):
            if cached.get(k) not in (None, "", []):
                setattr(info, k, cached[k])
    stale = {source: e for source, e in failed.items() if source not in never}
    if stale:
        info.errors = [e for e in info.errors if e not in stale.values()]
        info.errors += [e for e in cached.get("errors", []) if e.partition(": ")[0] in stale]
        info.fetched_at = cached.get("fetched_at", 0)
    return list(stale.values())


def day(t: float) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(t))


def _cache() -> Path:
    checkout = Path(__file__).resolve().parents[2]
    if (checkout / "pyproject.toml").exists():
        return checkout / ".jlcq-cache/parts.json"
    try:                            # installed as a package
        return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "jlcq/parts.json"
    except RuntimeError:
        raise ValueError("there is no home folder to keep part data in: set XDG_CACHE_HOME to a folder") from None


class PartDB:
    def __init__(self, path: Path | None = None, ttl_days: float = 14, offline: bool = False, refresh: bool = False):
        self.path, self.ttl, self.offline, self.refresh = path or _cache(), ttl_days * 86400, offline, refresh
        self.data: dict[str, dict] = self._load()
        self.fetched: list[str] = []
        self.notes: dict[str, str] = {}     # why a part still has its cached data (this run only)

    def get(self, code: str) -> PartInfo | None:
        code = code.strip().upper()
        if not re.fullmatch(r"C\d+", code):
            return None
        cached = self.data.get(code)
        fresh = (cached and time.time() - cached.get("fetched_at", 0) < self.ttl
                 and cached.get("jlc_detail")
                 and (cached.get("ladder") or cached.get("jlc_price") is not None)
                 and not _unanswered(cached.get("errors", [])))
        if self.offline and not cached:
            return None
        if not (self.offline or code in self.fetched or (fresh and not self.refresh)):
            info = fetch(code)
            if cached and (stale := _keep_cached(info, cached)):
                self.notes[code] = f"could not refresh ({'; '.join(stale)}), using data of {day(info.fetched_at)}"
            self.data[code] = asdict(info)
            self.fetched.append(code)
        info = PartInfo(**{k: v for k, v in self.data[code].items() if k in PartInfo.__dataclass_fields__})
        if code in self.notes:
            info.errors = [*info.errors, self.notes[code]]
        return info

    def expired(self, info: PartInfo) -> bool:
        """Offline data older than ttl_days."""
        return self.offline and 0 < info.fetched_at < time.time() - self.ttl

    def _load(self) -> dict[str, dict]:
        if not self.path.exists():
            return {}
        try:
            return json.loads(self.path.read_text())
        except ValueError:     # cut off or not JSON
            bad = self.path.with_name(self.path.name + ".bad")
            self.path.replace(bad)
            print(f"  ! damaged parts cache moved to {bad}. Parts are looked up again when online.", file=sys.stderr)
            return {}

    def save(self) -> None:
        """Add this run's lookups to the file, which another run may have changed meanwhile."""
        if not self.fetched:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            data = self._load() | {code: self.data[code] for code in self.fetched}
            tmp = self.path.with_name(f"{self.path.name}.{os.getpid()}")
            tmp.write_text(json.dumps(data, indent=1, sort_keys=True))
            tmp.replace(self.path)
        except OSError as e:        # the quote is good without it
            print(f"  ! the parts that were looked up couldn't be kept: {e}", file=sys.stderr)
