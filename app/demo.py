"""Sinov rejimi: API kalit kiritilmaganda genfin o'rniga ishlaydi (soxta ma'lumotlar)."""
import itertools
from datetime import date, timedelta

_ids = itertools.count(1000)

COUNTERPARTIES = [
    {"id": i + 1, "name": n, "counterparty_type": t, "phone": "", "is_active": True}
    for i, (n, t) in enumerate([
        ("Демо клиент 1", "client"), ("Демо клиент 2", "client"), ("Демо клиент 3", "client"),
        ("Демо монтажник", "client"), ("Демо объект", "client"), ("Демо поставщик", "supplier"),
    ])
]

_inv_src = [
    ("TML полуотвод DN 32", 0.32, 0.46, 400), ("TML полуотвод DN 50", 1.5, 2.15, 120),
    ("TML труба PPR DN 32", 1.3, 1.85, 600), ("TML труба PN20 DN 20", 0.7, 1.05, 800),
    ("TDS шаровой кран с ракором 1", 9.5, 13.33, 40), ("TDS шаровой кран с ракором 3/4", 7.0, 9.73, 26),
    ("TDS обратный клапан DN 1", 5.2, 7.6, 9), ("TDS нипель (бочонок) 1", 1.4, 2.13, 5),
    ("Металл тройник 1", 4.8, 6.88, 2), ("Клапан безопасности 6 бар 1/2", 10.5, 15.0, 0),
    ("Бойлер косвенного нагрева, 200 л", 470, 640, 3), ("Циркуляционный насос 25/60", 55, 78, 6),
]
INVENTORY = [
    {"id": 100 + i, "item_type": "product", "name": n, "sku": f"D-{i}", "quantity": f"{q:.2f}", "unit": 1,
     "unit_name": "шт", "unit_price": f"{c:.2f}", "sale_price": f"{p:.2f}", "currency": "USD"}
    for i, (n, c, p, q) in enumerate(_inv_src)
]
DIRECTIONS = [{"id": 1, "name": "AURATON", "kind": "project", "status": "active"}]
OBLIGATIONS = []


def _seed():
    d0 = date.today()
    for k, (cp, days, items) in enumerate([
        (1, 1, [(100, 40), (104, 6)]), (2, 3, [(102, 24), (108, 4)]), (1, 12, [(111, 2), (109, 2)]),
        (3, 0, [(110, 1), (105, 12)]), (4, 0, [(101, 12)]),
    ]):
        its = []
        for inv_id, q in items:
            inv = next(x for x in INVENTORY if x["id"] == inv_id)
            its.append({"inventory": inv_id, "name": inv["name"], "quantity": f"{q:.2f}", "price": inv["sale_price"]})
        amount = sum(float(i["quantity"]) * float(i["price"]) for i in its)
        cpo = next(c for c in COUNTERPARTIES if c["id"] == cp)
        OBLIGATIONS.append({
            "id": next(_ids), "direction": 1, "direction_name": "AURATON", "counterparty": cp,
            "counterparty_name": cpo["name"], "date": (d0 - timedelta(days=days)).isoformat(),
            "amount": f"{amount:.2f}", "currency": "USD", "transfer": "we_gave",
            "description": f"Накладная № {900 + k}", "is_planned": False, "items": its,
        })


_seed()


def _page(rows, params):
    size = int(params.get("page_size", 10))
    page = int(params.get("page", 1))
    chunk = rows[(page - 1) * size: page * size]
    return {"count": len(rows), "next": "x" if page * size < len(rows) else None, "previous": None, "results": chunk}


def _debts():
    acc = {}
    for o in OBLIGATIONS:
        sign = 1 if o["transfer"] == "we_gave" else -1
        acc[o["counterparty"]] = acc.get(o["counterparty"], 0) + sign * float(o["amount"])
    rec = [{"counterparty_id": k, "name": "", "type": "client", "amount": v} for k, v in acc.items() if v > 0]
    pay = [{"counterparty_id": k, "name": "", "type": "supplier", "amount": -v} for k, v in acc.items() if v < 0]
    return {"summary": {}, "receivables": rec, "payables": pay}


def handle(method, path, params, body):
    p = "/" + path.strip("/") + "/"
    if method == "GET" and p == "/counterparties/":
        return _page(COUNTERPARTIES, params)
    if method == "GET" and p == "/accounting/inventory/":
        return _page(INVENTORY, params)
    if method == "GET" and p == "/directions/":
        return _page(DIRECTIONS, params)
    if method == "GET" and p == "/operations/exchange-rates/":
        return [{"currency": "USD", "rate": "12950.00"}]
    if method == "GET" and p == "/reports/debts/":
        return _debts()
    if method == "GET" and p == "/obligations/":
        rows = sorted(OBLIGATIONS, key=lambda o: o["date"], reverse=True)
        if params.get("counterparty"):
            rows = [o for o in rows if str(o["counterparty"]) == str(params["counterparty"])]
        return _page(rows, params)
    if method == "POST" and p == "/obligations/":
        items = body.get("items") or []
        amount = sum(float(i["quantity"]) * float(i["price"]) for i in items) if items else float(body.get("amount") or 0)
        sign = -1 if body["transfer"] == "we_gave" else 1
        for i in items:
            inv = next((x for x in INVENTORY if x["id"] == i.get("inventory")), None)
            if inv:
                inv["quantity"] = f"{float(inv['quantity']) + sign * float(i['quantity']):.3f}"
        cp = next((c for c in COUNTERPARTIES if c["id"] == body.get("counterparty")), {"name": ""})
        o = dict(body, id=next(_ids), amount=f"{amount:.2f}", counterparty_name=cp["name"], direction_name="AURATON", is_planned=False)
        OBLIGATIONS.append(o)
        return o
    if method == "PATCH" and p.startswith("/counterparties/"):
        cp = next((c for c in COUNTERPARTIES if str(c["id"]) == p.strip("/").split("/")[1]), None)
        if cp is None:
            raise KeyError(f"demo: {p}")
        cp.update({k: v for k, v in (body or {}).items() if k in ("phone", "name", "counterparty_type")})
        return cp
    if method == "GET" and p.startswith("/counterparties/") and p.endswith("/balance/"):
        return {"balance": 0}
    raise KeyError(f"demo: {method} {p}")
