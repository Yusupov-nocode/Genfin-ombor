"""Veb-ilova va Telegram bot uchun umumiy yordamchilar: genfin ulanishi, kurs, balans, tarix, telefon."""
import os
import re

from . import db
from .genfin import Genfin

_gf = None


def gf() -> Genfin:
    global _gf
    s = db.get_settings()
    key = s.get("api_key") or os.environ.get("GENFIN_API_KEY", "")
    url = s.get("api_url") or os.environ.get("GENFIN_API_URL", "https://genfin.upgrow.uz/api")
    if _gf is None or _gf.api_key != key or _gf.base_url != url.rstrip("/"):
        _gf = Genfin(url, key)
    return _gf


def fnum(x, d=0.0):
    try:
        return float(str(x).replace(" ", "").replace(",", "."))
    except (TypeError, ValueError):
        return d


async def get_rate():
    s = db.get_settings()
    if s.get("rate_mode") == "auto":
        try:
            r = await gf().usd_rate()
            if r > 0:
                return r
        except Exception:
            pass
    return fnum(s.get("rate_manual"), 12950) or 12950


def to_usd(amount, currency, rate):
    amount = fnum(amount)
    return amount if (currency or "USD") == "USD" else amount / rate


async def balance_usd(cp_id: int, force=False) -> float:
    """Musbat = kontragent bizdan qarz, manfiy = biz undan qarz (USD)."""
    rate = await get_rate()
    cur = db.get_settings().get("debt_currency", "USD")
    d = await gf().debts(force)
    val = 0.0
    for r in d.get("receivables", []):
        if r.get("counterparty_id") == cp_id:
            val += fnum(r.get("amount"))
    for r in d.get("payables", []):
        if r.get("counterparty_id") == cp_id:
            val -= fnum(r.get("amount"))
    return round(to_usd(val, cur, rate), 2)


async def history_rows(cp_id: int):
    """Kontragentning genfin'dagi hujjatlari, har bir tovar alohida qator (yangilari birinchi)."""
    rate = await get_rate()
    rows = []
    for o in await gf().obligations(counterparty=cp_id, max_pages=10):
        cur = o.get("currency") or "UZS"
        sign = 1 if o.get("transfer") == "we_gave" else -1
        desc = o.get("description") or ""
        items = o.get("items") or []
        if not items:
            rows.append({"date": o.get("date"), "doc": desc[:40], "name": "(без товаров)", "qty": 0, "price": 0,
                         "sum": sign * to_usd(o.get("amount"), cur, rate), "transfer": o.get("transfer"), "oid": o["id"],
                         "items": False})
        for it in items:
            q_, p_ = fnum(it.get("quantity")), to_usd(it.get("price"), cur, rate)
            rows.append({"date": o.get("date"), "doc": desc[:40], "name": it.get("name") or "", "qty": q_, "price": p_,
                         "sum": sign * q_ * p_, "transfer": o.get("transfer"), "oid": o["id"], "items": True})
    return rows


# ---------- telefon raqamlari ----------
def norm_phone(s) -> str:
    """Telefonni bitta ko'rinishga keltiradi: '+998901234567'. Bo'sh yoki noto'g'ri bo'lsa ''."""
    d = re.sub(r"\D", "", str(s or ""))
    if len(d) == 9:
        d = "998" + d
    if len(d) < 9:
        return ""
    return "+" + d


async def counterparty(cp_id: int, force=False):
    for c in await gf().counterparties(force):
        if c.get("id") == cp_id:
            return c
    return None


async def find_by_phone(phone: str, force=False):
    p = norm_phone(phone)
    if not p:
        return []
    return [c for c in await gf().counterparties(force) if norm_phone(c.get("phone")) == p]
