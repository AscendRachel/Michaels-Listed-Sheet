"""Business rules: source status, title matching and pricing.

Everything here is a pure function (no database, no network) so it can be unit tested.
The source-status rules follow column W ("SOURCE STATUS") of the Listed Sheet, in the same order.
"""

from __future__ import annotations

import math
import re
from datetime import datetime, timedelta

from . import variations

# ------------------------------------------------------------------ text helpers
CODE_MARKERS = re.compile(r"\(function\s*\(|P\.when\(|\{\s*var\s|window\.|document\.|=>\s*\{")


def strip_code(text: str | None) -> str:
    """Cut off JavaScript that scrapers sometimes pick up along with Amazon's delivery text."""
    text = text or ""
    m = CODE_MARKERS.search(text)
    return re.sub(r"\s+", " ", text[: m.start()] if m else text).strip()


def to_float(v) -> float | None:
    try:
        f = float(str(v).replace("$", "").replace(",", "").strip())
        return f if f == f else None
    except (TypeError, ValueError):
        return None


def to_bool(v) -> int:
    t = str(v).strip().upper()
    if t in ("TRUE", "YES", "Y", "CHECKED"):
        return 1
    try:
        return 1 if float(t) > 0 else 0
    except ValueError:
        return 0


# Amazon image addresses look like https://m.media-amazon.com/images/I/81IhpPoiBmL._AC_SL1500_.jpg: an id, then a size
# code, then the extension. Keep only id + extension so any size can be asked for later (the grid uses small ones).
AMZ_IMAGE_RE = re.compile(r"^https?://m\.media-amazon\.com/images/I/([A-Za-z0-9%+_-]+)\.(?:[^/?#]*\.)?(jpg|jpeg|png)(?:[?#].*)?$", re.I)


def amazon_image_base(url: str | None) -> str:
    """The size-free address of an Amazon product image (' when it isn't one we can use)."""
    url = (url or "").strip()
    m = AMZ_IMAGE_RE.match(url)
    if m:
        return f"https://m.media-amazon.com/images/I/{m.group(1)}.{m.group(2).lower()}"
    return url[:500] if url.startswith("https://") and "/images/" in url else ""


ASIN_RE = re.compile(r"/(?:dp|gp/product)/([A-Z0-9]{10})", re.I)


def asin_from_link(link: str | None) -> str:
    m = ASIN_RE.search(link or "")
    return m.group(1).upper() if m else ""


# ------------------------------------------------------------------ source status
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August",
          "September", "October", "November", "December"]
MONTH_RE = re.compile(r"(" + "|".join(MONTHS) + r")\s+(\d{1,2})")
RUN_FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M", "%m/%d/%Y %H:%M:%S", "%m/%d/%Y %H:%M")

STATUSES = ["Out of Stock", "OOS Different Item", "OOS Variation", "High Price", "Low Inventory", "TimeFrame", "Low Price",
            "Manual Check", "Check Inventory", "Normal", "Not checked"]


PROBLEM_STATUSES = ("Out of Stock", "OOS Different Item", "OOS Variation", "High Price", "Low Inventory", "TimeFrame",
                    "Low Price", "Manual Check", "Check Inventory")


def issue_of(p, title_threshold: float) -> str:
    """The issue a product shows right now ('' = none): a problem status, else a listing/title problem."""
    if p["status"] in PROBLEM_STATUSES:
        return p["status"]
    title, ok = p["title"] or "", p["title_ok"] or ""
    if title and ok != title:
        if p["title_conflict"]:
            return "Listing changed"
        if p["title_score"] is not None and p["title_score"] < title_threshold:
            return "Title mismatch"
    return ""


def scrap_price(text: str | None) -> float | None:
    m = re.search(r"\$([\d,]+\.?\d*)", text or "")
    return float(m.group(1).replace(",", "")) if m else None


def parse_run(run_at: str | None) -> datetime | None:
    for fmt in RUN_FORMATS:
        try:
            return datetime.strptime((run_at or "").strip()[:19], fmt)
        except ValueError:
            continue
    return None


def lead_days(delivery: str | None, run_at: str | None) -> int | None:
    """Whole calendar days from the day of the check to the earliest delivery day in the text: tomorrow is day 1, so a
    product that arrives tomorrow is inside an allowance of 1 day, whatever time of day it was checked."""
    run = parse_run(run_at)
    best = earliest_delivery(delivery, run_at)
    return None if best is None or run is None else (best.date() - run.date()).days


# Amazon sometimes gives no date at all: "Get it tomorrow", "overnight by 10 PM".
RELATIVE_RE = re.compile(r"\b(today|tonight|tomorrow|overnight)\b", re.I)
RELATIVE_DAYS = {"today": 0, "tonight": 0, "tomorrow": 1, "overnight": 1}


def earliest_delivery(delivery: str | None, run_at: str | None) -> datetime | None:
    """The earliest delivery day mentioned in Amazon's delivery text: a date (year taken from the check date) or a word
    like tomorrow or overnight."""
    run = parse_run(run_at)
    if not run:
        return None
    today = datetime(run.year, run.month, run.day)
    best = None
    for m in MONTH_RE.finditer(delivery or ""):
        try:
            d = datetime(run.year, MONTHS.index(m.group(1)) + 1, int(m.group(2)))
        except ValueError:
            continue
        if d < today - timedelta(days=60):
            d = d.replace(year=run.year + 1)
        if best is None or d < best:
            best = d
    for m in RELATIVE_RE.finditer(delivery or ""):
        d = today + timedelta(days=RELATIVE_DAYS[m.group(1).lower()])
        if best is None or d < best:
            best = d
    return best


def _get(p, key):
    try:
        return p[key]
    except (KeyError, IndexError):
        return None


_DIM_NUM = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+"
_DIM_WORD_UNIT = (r"(?:inches|inch|in\.?|centimeters?|centimetres?|cm|millimeters?|millimetres?|mm|"
                  r"meters?|metres?|m|feet|foot|ft\.?)(?![a-z])")             # a word unit must end there: "12 mmx" is not mm
_DIM_MARK_UNIT = r"(?:\"|″|”|''|')"                                              # 12"L x 8"W: a mark may be followed by a label
_DIM_TOKEN = re.compile(rf"({_DIM_NUM})\s*({_DIM_WORD_UNIT}|{_DIM_MARK_UNIT})?", re.I)
_TO_INCHES = {"in": 1.0, "inch": 1.0, "inches": 1.0, '"': 1.0, "″": 1.0, "”": 1.0, "''": 1.0,
              "cm": 1 / 2.54, "centimeter": 1 / 2.54, "centimeters": 1 / 2.54, "centimetre": 1 / 2.54, "centimetres": 1 / 2.54,
              "mm": 1 / 25.4, "millimeter": 1 / 25.4, "millimeters": 1 / 25.4, "millimetre": 1 / 25.4, "millimetres": 1 / 25.4,
              "m": 39.3701, "meter": 39.3701, "meters": 39.3701, "metre": 39.3701, "metres": 39.3701,
              "ft": 12.0, "feet": 12.0, "foot": 12.0, "'": 12.0}
# Which size the Dimensions column shows when Amazon lists more than one. The scraper sends each under its own key.
DIM_PREFER = ("dim_product", "dim_package")


def parse_dimensions(text: str | None) -> str:
    """Amazon's size line as inches in one format: '12 x 8 x 3 inches' -> '12 × 8 × 3 in', '40 x 30 x 1.2 cm' -> '15.75 × 11.81 × 0.47 in'.
    Anything after a ';' (Amazon often adds the weight there) is ignored. '' when there is no number at all; a line with
    numbers but no unit it can convert is kept as Amazon wrote it, so nothing is lost."""
    s = re.sub(r"[‎‏‪-‮]", "", str(text or "")).strip()
    s = re.sub(r"\s+", " ", s.split(";")[0]).strip()
    if not s or len(s) > 160:
        return ""
    found = [(m.group(1), (m.group(2) or "").lower().rstrip(".")) for m in _DIM_TOKEN.finditer(s)]
    if not found:
        return ""
    units, nxt = [], ""
    for _, u in reversed(found):                      # "12 x 8 x 3 inches": the unit written last belongs to every number before it
        nxt = u or nxt
        units.append(nxt)
    units.reverse()
    if not all(u in _TO_INCHES for u in units):
        return s[:120]
    vals = [float(n.replace(",", "")) * _TO_INCHES[u] for (n, _), u in zip(found, units)]
    return " × ".join(f"{v:.2f}".rstrip("0").rstrip(".") for v in vals) + " in"


def title_problem(p, title_threshold: float = 50) -> str:
    """'changed' when the Amazon title shows a different item, 'mismatch' when too few of the catalog words are in it,
    '' when it is fine or someone already accepted it. p needs title, title_ok, title_conflict, title_score."""
    title = _get(p, "title") or ""
    if not title or (_get(p, "title_ok") or "") == title:
        return ""
    if _get(p, "title_conflict"):
        return "changed"
    score = _get(p, "title_score")
    return "mismatch" if score is not None and score < title_threshold else ""


def variation_problem(p) -> bool:
    return variations.differs(_get(p, "variation"), _get(p, "amazon_variation"))


def compute_status(p, timeframe_days: float, title_threshold: float = 50) -> str:
    """p needs: availability, inventory, source_price, price, delivery, run_at, listed, and (for the listing checks)
    title, title_ok, title_conflict, title_score, variation, amazon_variation."""
    a = p["availability"] or ""
    al = a.lower()
    inv = bool(p["inventory"])
    src = p["source_price"]
    v = scrap_price(p["price"])
    lead = lead_days(p["delivery"], p["run_at"])
    # What Amazon sells is not our item (or not our variation): its price and stock say nothing about ours.
    tp = title_problem(p, title_threshold)
    if inv and tp == "changed":
        return "OOS Different Item"
    if inv and variation_problem(p):
        return "OOS Variation"
    if inv and lead is not None and lead > timeframe_days:         # a product with Inventory unchecked is already off sale: its delivery time is no issue
        return "TimeFrame"
    if inv and ("currently unavailable" in al or "temporarily out of stock" in al):       # Amazon also adds "We don't know when or if this item will be back in stock."
        return "Out of Stock"
    if inv and "only" in al:
        return "Low Inventory"
    if inv and src is not None and v is not None and src < v:
        return "High Price"
    if inv and v and src is not None and src > v:
        return "Low Price"
    if inv and (a == "Availability not found" or "unable to access page" in al):       # the scraper couldn't read the page
        return "Manual Check"
    # Check Inventory means "turn it on": not when ticking it would only make it OOS Different Item, OOS Variation or TimeFrame
    if (not inv and p["listed"] and al.startswith("in stock")         # "Unable to access page", "Temporarily out of stock." ... are not stock
            and tp != "changed" and not variation_problem(p) and not (lead is not None and lead > timeframe_days)):
        return "Check Inventory"
    if inv and a and tp == "mismatch":             # nothing else is wrong, but the title doesn't look like our product
        return "Manual Check"
    return "Normal" if a else "Not checked"


def explain_status(p, timeframe_days: float) -> str:
    """One plain-English line saying why a product has its status."""
    v = scrap_price(p["price"])
    money = lambda x: "—" if x is None else f"${x:,.2f}"
    st = p["status"]
    if st in ("High Price", "Low Price"):
        return f"Amazon is {money(v)}, your source price is {money(p['source_price'])}."
    if st == "TimeFrame":
        lead = lead_days(p["delivery"], p["run_at"])
        return (f"Earliest delivery is day {lead} after the check (tomorrow is day 1; limit {timeframe_days:g})."
                if lead is not None else "Delivery is further out than allowed.")
    if st == "Out of Stock":
        return "Amazon says “Currently unavailable.”"
    if st == "Low Inventory":
        return f"Amazon says “{p['availability']}”."
    if st == "Check Inventory":
        return f"Amazon says “{p['availability']}” but inventory is off."
    if st == "OOS Different Item":
        return "The Amazon listing changed to a different item (pack count or size no longer matches)."
    if st == "OOS Variation":
        return f"Amazon shows “{p['amazon_variation']}” but the catalog variation is “{p['variation']}”."
    if st == "Manual Check":
        if title_problem(p) == "mismatch":
            return "The Amazon title doesn't look like this product. Open it and check."
        return "The scraper couldn't open the Amazon page." if "unable to access" in (p["availability"] or "").lower() else "Availability couldn't be read."
    if st == "Not checked":
        return "No Amazon check yet."
    return "No issues from the last check."


# ------------------------------------------------------------------ title check
def title_check(catalog: str | None, amazon: str | None) -> tuple[int | None, str]:
    """Score 0-100 for how well the Amazon title matches the catalog name, plus a short note.
    The matching itself lives in titles.py (it also reports whether the listing really changed)."""
    from . import titles
    score, note, _ = titles.check(catalog, amazon)
    return score, note

# ------------------------------------------------------------------ pricing
# One fee table: the 3PL fee for a weight in ounces (first tier whose "max" is at least the rounded weight), plus the buffer.
# To change rates later, edit the tiers on the Pricing tab; there is no second set of rates.
DEFAULT_PRICING = {
    "markup": 1.53, "fee_buffer": 5, "active_table": "current",
    "tables": {
        "current": [{"max": a, "fee": b} for a, b in [
            (4, 4.36), (8, 4.68), (12, 5.62), (16, 6.33), (32, 9.21), (48, 10.93), (64, 12.06), (80, 13.08),
            (96, 14.26), (112, 15.28), (128, 16.4), (144, 17.53), (160, 18.66)]],
    },
}
TABLE_LABELS = {"current": "3PL fee by weight"}      # one fee table; the app keeps no second "new rates" table


def fee_for(weight: float | None, pr: dict) -> float | None:
    """3PL fee for a weight in ounces: weight rounded like the sheet's ROUND(), first tier that fits, plus buffer."""
    if weight is None:
        return None
    r = math.floor(weight + 0.5)
    for t in pr["tables"].get(pr["active_table"], []):
        if r <= t["max"]:
            return round(t["fee"] + pr["fee_buffer"], 2)
    return None


def auto_from_fee(source_price: float | None, fee: float | None, pr: dict) -> float | None:
    """(source + fee) x markup, rounded down to whole dollars, plus .99."""
    if fee is None or source_price is None:
        return None
    return math.floor((source_price + fee) * pr["markup"]) + 0.99


def auto_price(weight: float | None, source_price: float | None, pr: dict) -> float | None:
    """Automation selling price for a weight: look up the 3PL fee, then price from it."""
    return auto_from_fee(source_price, fee_for(weight, pr), pr)


def price_breakdown(weight, source_price, pr: dict) -> dict:
    fee = fee_for(weight, pr)
    if fee is None or source_price is None:
        return {"fee": fee, "cost": None, "selling": None, "auto": None, "margin": None}
    cost = source_price + fee
    selling = cost * pr["markup"]
    auto = math.floor(selling) + 0.99
    return {"fee": fee, "cost": round(cost, 2), "selling": round(selling, 2), "auto": round(auto, 2),
            "margin": round((auto - cost) / auto, 4) if auto else None}



