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


async def direction_id():
    name = (db.get_settings().get("direction_name") or "").strip().lower()
    if not name:
        return None
    for d in await gf().directions():
        if d.get("name", "").strip().lower() == name:
            return d["id"]
    return None


def reserved(exclude_id=None):
    """Yig'ilayotgan (hali jo'natilmagan) sotuvlarda band qilingan miqdor: {inventory_id: qty}.
    Yetkazib beruvchidan sotib olinadigan qismi band hisoblanmaydi — u ombordan emas, kirimdan keladi."""
    res = {}
    for r in db.q("SELECT n.id, l.inventory_id, l.qty FROM nakls n JOIN nakl_lines l ON l.nakl_id=n.id "
                  "WHERE n.status='pending' AND n.kind='sale'"):
        if r["id"] != exclude_id:
            res[r["inventory_id"]] = res.get(r["inventory_id"], 0) + r["qty"]
    for r in db.q("SELECT n.id, b.inventory_id, b.qty FROM nakls n JOIN nakl_buys b ON b.nakl_id=n.id "
                  "WHERE n.status='pending' AND n.kind='sale' AND b.posted_nakl_id IS NULL"):   # kirim qilingani endi omborda
        if r["id"] != exclude_id:
            res[r["inventory_id"]] = res.get(r["inventory_id"], 0) - r["qty"]
    return {k: round(v, 4) for k, v in res.items() if v > 0.0001}


async def goods(force=False):
    rate = await get_rate()
    groups = {r["inventory_id"]: r["grp"] for r in db.q("SELECT * FROM groups")}
    res = reserved()
    out = []
    for it in await gf().inventory(force):
        name = it.get("name", "")
        cur = it.get("currency") or "UZS"
        out.append({
            "id": it["id"], "name": name, "sku": it.get("sku") or "",
            "qty": fnum(it.get("quantity")), "res": res.get(it["id"], 0), "unit": it.get("unit_name") or "",
            "price": round(to_usd(it.get("sale_price"), cur, rate), 4),
            "cost": round(to_usd(it.get("unit_price"), cur, rate), 4),
            "group": groups.get(it["id"]) or (name.split()[0] if name.split() else "Разное"),
        })
    out.sort(key=lambda x: (x["group"].lower(), x["name"].lower()))
    return out


# ---------- xodimlar (menejer, komplektovshik) ----------
STAFF_ROLE = {"manager": "Менеджер", "picker": "Комплектовщик"}


def staff(sid):
    return db.q1("SELECT * FROM staff WHERE id=? AND active=1", (sid,)) if sid else None


def staff_by_name(kind, name):
    name = (name or "").strip()
    return db.q1("SELECT * FROM staff WHERE kind=? AND name=? AND active=1 ORDER BY id LIMIT 1", (kind, name)) if name else None


def staff_by_phone(phone):
    p = norm_phone(phone)
    if not p:
        return []
    return [s for s in db.q("SELECT * FROM staff WHERE active=1 AND kind IN ('manager','picker')") if norm_phone(s.get("phone")) == p]
