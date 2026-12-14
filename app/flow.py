"""Nakladnoy jarayoni.

1. Menejer nakladnoyni yaratadi — u «pending» (yig'ilmoqda) holatida turadi, genfin'ga hali yozilmaydi.
   Sotuvda ombordagi tovar band qilinadi; yetmagan qismi uchun yetkazib beruvchi va kirim narxi ko'rsatiladi.
2. Komplektovshik Telegram'da «Yuk jo'natildi» (kirimda «Qabul qilindi») tugmasini bosadi yoki administrator
   dasturda «Провести вручную» qiladi.
3. Shunda genfin'ga avval yetkazib beruvchilardan kirimlar, keyin sotuvning o'zi yoziladi.
"""
import asyncio
import logging
from datetime import date, datetime

from . import core, db
from .core import fnum
from .genfin import GenfinError

log = logging.getLogger("ombor.flow")
_lock = asyncio.Lock()   # bir vaqtda ikki marta o'tkazib yubormaslik uchun


class FlowError(Exception):
    pass


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def gf_message(e: Exception) -> str:
    if isinstance(e, GenfinError):
        msg = {401: "неверный API-ключ genfin", 402: "подписка genfin истекла", 403: "нет доступа в genfin",
               429: "лимит запросов genfin"}.get(e.status)
        return msg or f"genfin {e.status}: {str(e.detail)[:200]}"
    return str(e)[:200] or type(e).__name__


# ---------- tekshirish ----------
async def prepare(b: dict, u: dict, exclude_id=None) -> dict:
    """Brauzerdan kelgan nakladnoyni tekshiradi va saqlashga tayyor ko'rinishga keltiradi."""
    kind = "purchase" if b.get("kind") == "purchase" else "sale"
    lines = [l for l in b.get("lines", []) if fnum(l.get("qty")) > 0]
    if not b.get("client_id"):
        raise FlowError("Не выбран контрагент")
    if not lines:
        raise FlowError("Накладная пустая")
    picker = core.staff_by_name("picker", b.get("picker"))
    if not picker:
        raise FlowError("Выберите комплектовщика: он соберёт груз и подтвердит отправку в Telegram")
    manager = core.staff_by_name("manager", b.get("manager"))
    inv = {g["id"]: g for g in await core.goods()}
    seen = set()
    for l in lines:
        g = inv.get(l.get("inventory_id"))
        if not g:
            raise FlowError(f"Товар не найден в genfin: {l.get('name')}")
        if g["id"] in seen:
            raise FlowError(f"Товар указан дважды: {g['name']}")
        seen.add(g["id"])
        if fnum(l.get("price")) < 0:
            raise FlowError(f"Неверная цена: {g['name']}")
        base = g["price"] if kind == "sale" else g["cost"]
        if not u.get("can_edit_price") and u.get("role") != "admin" and abs(fnum(l.get("price")) - base) > 0.005:
            raise FlowError("У вас нет права менять цену")
    buys = []
    if kind == "sale":
        res = core.reserved(exclude_id)
        sup = {c["id"]: c for c in await core.gf().counterparties() if c.get("counterparty_type") == "supplier"}
        given = {str(k): v for k, v in (b.get("buys") or {}).items()}
        for l in lines:
            g = inv[l["inventory_id"]]
            avail = g["qty"] - res.get(g["id"], 0)
            need = round(fnum(l["qty"]) - max(0.0, avail), 4)
            if need <= 0:
                continue
            x = given.get(str(g["id"])) or {}
            s = sup.get(int(fnum(x.get("sup"))))
            if not s:
                raise FlowError(f"Не хватает на складе: {g['name']} (нужно ещё {need:g}). Выберите, у кого берём.")
            price = fnum(x.get("price"), -1)
            if price <= 0:
                raise FlowError(f"Укажите цену закупа: {g['name']}")
            buys.append({"inventory_id": g["id"], "name": g["name"], "qty": need, "price": price,
                         "supplier_id": s["id"], "supplier_name": s.get("name", "")})
    return {"kind": kind, "lines": lines, "buys": buys, "inv": inv, "picker": picker, "manager": manager}


def _save_lines(nid, p):
    db.ex("DELETE FROM nakl_lines WHERE nakl_id=?", (nid,))
    db.ex("DELETE FROM nakl_buys WHERE nakl_id=?", (nid,))
    for l in p["lines"]:
        g = p["inv"].get(l["inventory_id"]) or {}
        db.ex("INSERT INTO nakl_lines(nakl_id,inventory_id,name,qty,price,cost) VALUES(?,?,?,?,?,?)",
              (nid, l["inventory_id"], g.get("name") or l.get("name"), fnum(l["qty"]), fnum(l["price"]), g.get("cost", 0)))
    for x in p["buys"]:
        db.ex("INSERT INTO nakl_buys(nakl_id,inventory_id,name,qty,price,supplier_id,supplier_name) VALUES(?,?,?,?,?,?,?)",
              (nid, x["inventory_id"], x["name"], x["qty"], x["price"], x["supplier_id"], x["supplier_name"]))


def _total(p):
    return round(sum(fnum(l["qty"]) * fnum(l["price"]) for l in p["lines"]), 2)


async def create(b: dict, u: dict) -> int:
    p = await prepare(b, u)
    no = str(db.next_counter("nakl_counter"))
    nid = db.ex("""INSERT INTO nakls(no,date,kind,client_id,client_name,total,currency,project,manager,picker,comment,
                   created_by,created_at,status,picker_id,manager_id,created_by_id)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (no, date.today().isoformat(), p["kind"], b["client_id"], b.get("client_name", ""), _total(p), "USD",
                 b.get("project", ""), p["manager"]["name"] if p["manager"] else "", p["picker"]["name"], b.get("comment", ""),
                 u["name"], now(), "pending", p["picker"]["id"], p["manager"]["id"] if p["manager"] else None, u["id"]))
    _save_lines(nid, p)
    if b.get("project") and not db.q1("SELECT 1 FROM projects WHERE client_id=? AND name=? AND active=1", (b["client_id"], b["project"])):
        db.ex("INSERT INTO projects(name,client_id) VALUES(?,?)", (b["project"], b["client_id"]))
    return nid


def editable(nid: int, u: dict) -> dict:
    n = db.q1("SELECT * FROM nakls WHERE id=?", (nid,))
    if not n:
        raise FlowError("Накладная не найдена")
    if n.get("status") != "pending":
        raise FlowError("Накладная уже проведена или отменена — изменить нельзя")
    if u.get("role") != "admin" and n.get("created_by_id") != u["id"]:
        raise FlowError("Изменить или отменить может только тот, кто создал накладную, или администратор")
    if _lock.locked():
        raise FlowError("Накладная сейчас проводится, попробуйте через несколько секунд")
    if db.q1("SELECT 1 FROM nakl_buys WHERE nakl_id=? AND posted_nakl_id IS NOT NULL", (nid,)):
        raise FlowError("Приход от поставщика по этой накладной уже записан в genfin — её можно только провести")
    return n


async def update(nid: int, b: dict, u: dict) -> dict:
    n = editable(nid, u)
    p = await prepare(dict(b, client_id=n["client_id"]), u, exclude_id=nid)
    n2 = editable(nid, u)   # tekshiruv paytida komplektovshik tugmani bosgan bo'lishi mumkin
    db.ex("""UPDATE nakls SET kind=?,total=?,project=?,manager=?,picker=?,comment=?,picker_id=?,manager_id=?,post_error=NULL
             WHERE id=?""",
          (p["kind"], _total(p), b.get("project", ""), p["manager"]["name"] if p["manager"] else "", p["picker"]["name"],
           b.get("comment", ""), p["picker"]["id"], p["manager"]["id"] if p["manager"] else None, nid))
    _save_lines(nid, p)
    return n2


def cancel(nid: int, u: dict) -> dict:
    n = editable(nid, u)
    db.ex("UPDATE nakls SET status='cancelled', posted_at=?, posted_by=? WHERE id=?", (now(), u["name"], nid))
    return n


# ---------- genfin'ga o'tkazish ----------
def _description(n, extra=None):
    parts = [f"Накладная № {n['no']}"]
    for label, key in (("Проект", "project"), ("Менеджер", "manager"), ("Комплектовщик", "picker")):
        if n.get(key):
            parts.append(f"{label}: {n[key]}")
    if extra:
        parts.append(extra)
    if n.get("comment"):
        parts.append(n["comment"])
    return " | ".join(parts)


def _items(rows):
    return [{"inventory": r["inventory_id"], "name": r["name"], "quantity": f"{fnum(r['qty']):.2f}",
             "price": f"{fnum(r['price']):.2f}"} for r in rows]


async def post(nid: int, by: str) -> dict:
    """Nakladnoyni genfin'ga o'tkazadi. Avval yetkazib beruvchilardan kirimlar, keyin sotuv.
    Xato bo'lsa, nakladnoy «pending» holatida qoladi va xato matni post_error ga yoziladi."""
    async with _lock:
        n = db.q1("SELECT * FROM nakls WHERE id=?", (nid,))
        if not n:
            raise FlowError("Накладная не найдена")
        if n.get("status") != "pending":
            raise FlowError("Накладная уже проведена" if n.get("status") in (None, "done") else "Накладная отменена")
        today = date.today().isoformat()
        did = None
        try:
            did = await core.direction_id()
            lines = db.q("SELECT * FROM nakl_lines WHERE nakl_id=? ORDER BY id", (nid,))
            buys = db.q("SELECT * FROM nakl_buys WHERE nakl_id=? ORDER BY id", (nid,))
            # 1) yetishmagan tovarlar uchun kirimlar (har bir yetkazib beruvchiga alohida)
            groups = {}
            for x in buys:
                if not x.get("posted_nakl_id"):
                    groups.setdefault(x["supplier_id"], []).append(x)
            for sup_id, rows in groups.items():
                pno = str(db.next_counter("nakl_counter"))
                head = {"no": pno, "comment": ""}
                payload = {"date": today, "transfer": "they_gave", "counterparty": sup_id, "currency": "USD",
                           "description": _description(head, f"Приход под накладную № {n['no']}, клиент: {n['client_name']}"),
                           "items": _items(rows)}
                if did:
                    payload["direction"] = did
                try:
                    ob = await core.gf().create_obligation(payload)
                except Exception:
                    if db.get_settings().get("nakl_counter") == str(int(pno) + 1):
                        db.set_settings({"nakl_counter": pno})
                    raise
                total = round(sum(r["qty"] * r["price"] for r in rows), 2)
                pid = db.ex("""INSERT INTO nakls(no,date,kind,client_id,client_name,obligation_id,total,currency,manager,picker,
                               comment,created_by,created_at,status,parent_id,posted_at,posted_by)
                               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                            (pno, today, "purchase", sup_id, rows[0]["supplier_name"], (ob or {}).get("id"), total, "USD",
                             n.get("manager", ""), n.get("picker", ""), f"под накладную № {n['no']}", by, now(), "done", nid, now(), by))
                for r in rows:
                    db.ex("INSERT INTO nakl_lines(nakl_id,inventory_id,name,qty,price,cost) VALUES(?,?,?,?,?,?)",
                          (pid, r["inventory_id"], r["name"], r["qty"], r["price"], r["price"]))
                    db.ex("UPDATE nakl_buys SET posted_nakl_id=? WHERE id=?", (pid, r["id"]))
            # sotib olingan qismning tannarxi — kirim narxi (foydani to'g'ri hisoblash uchun)
            for l in lines:
                bq = [x for x in buys if x["inventory_id"] == l["inventory_id"]]
                if bq and l["qty"] > 0:
                    qb = min(l["qty"], sum(x["qty"] for x in bq))
                    pb = sum(x["qty"] * x["price"] for x in bq) / sum(x["qty"] for x in bq)
                    cost = (qb * pb + (l["qty"] - qb) * (l["cost"] or 0)) / l["qty"]
                    db.ex("UPDATE nakl_lines SET cost=? WHERE id=?", (round(cost, 4), l["id"]))
            # 2) nakladnoyning o'zi
            payload = {"date": today, "transfer": "we_gave" if n["kind"] == "sale" else "they_gave",
                       "counterparty": n["client_id"], "currency": "USD", "description": _description(n), "items": _items(lines)}
            if did:
                payload["direction"] = did
            ob = await core.gf().create_obligation(payload)
        except Exception as e:
            msg = gf_message(e)
            log.warning("post nakl %s failed: %s", nid, msg)
            db.ex("UPDATE nakls SET post_error=? WHERE id=?", (msg, nid))
            raise FlowError(msg)
        db.ex("UPDATE nakls SET status='done', obligation_id=?, date=?, posted_at=?, posted_by=?, post_error=NULL WHERE id=?",
              ((ob or {}).get("id"), today, now(), by, nid))
    from .tgbot import bot   # Telegram xabarlari fon rejimida: javobni kutib o'tirmaymiz
    asyncio.create_task(bot.after_post(nid))
    return db.q1("SELECT * FROM nakls WHERE id=?", (nid,))
