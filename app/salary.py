"""Ish haqi: xodimlar, oylik vedomost, avans va to'lovlar. Faqat dasturda saqlanadi (genfin'ga yozilmaydi), summalar so'mda.

Har oy alohida hisoblanadi: Hisoblandi = Oklad + KPI − Jarima; Qoldiq = Hisoblandi − shu oy uchun berilganlar.
Qoldiq keyingi oyga o'tmaydi. Oylik o'zgarsa, yangi summa ko'rsatilgan oydan boshlab amal qiladi.
"""
import base64
import re
from datetime import date, datetime

from fastapi import APIRouter, HTTPException, Request, Response

from . import db
from .core import fnum, norm_phone

router = APIRouter()
MONTH = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
PHOTO_MAX = 1_500_000   # bayt; brauzer rasmni oldindan kichraytirib yuboradi


def this_month():
    return date.today().strftime("%Y-%m")


def check_month(m):
    m = (m or "").strip() or this_month()
    if not MONTH.match(m):
        raise HTTPException(400, "Неверный месяц")
    return m


def emp_or_404(eid):
    e = db.q1("SELECT id,name,last_name,first_name,position,phone,hired,note,active,photo_v,(photo IS NOT NULL) AS has_photo FROM employees WHERE id=?", (eid,))
    if not e:
        raise HTTPException(404, "Сотрудник не найден")
    return e


def salary_for(eid, month):
    r = db.q1("SELECT amount FROM emp_salary WHERE emp_id=? AND from_month<=? ORDER BY from_month DESC, id DESC LIMIT 1", (eid, month))
    return r["amount"] if r else 0.0


def calc(eid, month):
    """Bitta xodimning bitta oy hisobi."""
    m = db.q1("SELECT * FROM emp_month WHERE emp_id=? AND month=?", (eid, month)) or {}
    std = salary_for(eid, month)
    base = m["base"] if m.get("base") is not None else std
    kpi, fine = m.get("kpi") or 0.0, m.get("fine") or 0.0
    pays = db.q("SELECT kind, SUM(amount) s FROM emp_pay WHERE emp_id=? AND month=? GROUP BY kind", (eid, month))
    adv = sum(p["s"] for p in pays if p["kind"] == "advance")
    paid = sum(p["s"] for p in pays if p["kind"] == "salary")
    accrued = base + kpi - fine
    return {"month": month, "std": std, "base": base, "base_custom": m.get("base") is not None,
            "kpi": kpi, "kpi_note": m.get("kpi_note") or "", "fine": fine, "fine_note": m.get("fine_note") or "",
            "accrued": accrued, "advance": adv, "paid": paid, "rest": accrued - adv - paid}


def months_between(a, b):
    y, m = int(a[:4]), int(a[5:])
    out = []
    while f"{y:04d}-{m:02d}" <= b and len(out) < 120:
        out.append(f"{y:04d}-{m:02d}")
        m += 1
        if m > 12:
            y, m = y + 1, 1
    return out


def clean(b, partial=False):
    out = {}
    if "last_name" in b or "first_name" in b or not partial:
        last = re.sub(r"\s+", " ", (b.get("last_name") or "")).strip()
        first = re.sub(r"\s+", " ", (b.get("first_name") or "")).strip()
        if not first:
            raise HTTPException(400, "Укажите имя")
        if not last:
            raise HTTPException(400, "Укажите фамилию")
        out.update(last_name=last, first_name=first, name=f"{first} {last}")
    if "position" in b:
        out["position"] = (b.get("position") or "").strip()
    if "phone" in b:
        raw = (b.get("phone") or "").strip()
        p = norm_phone(raw)
        if raw and not p:
            raise HTTPException(400, "Неверный номер телефона")
        out["phone"] = p
    if "hired" in b:
        h = (b.get("hired") or "").strip()
        if h:
            try:
                date.fromisoformat(h)
            except ValueError:
                raise HTTPException(400, "Неверная дата приёма")
        out["hired"] = h
    if "note" in b:
        out["note"] = (b.get("note") or "").strip()
    if "active" in b:
        out["active"] = 1 if b.get("active") else 0
    return out


# ---------- ro'yxat ----------
@router.get("/api/salary")
def salary_list(month: str = "", fired: int = 0):
    month = check_month(month)
    rows = []
    for e in db.q("SELECT id,name,last_name,first_name,position,phone,hired,active,photo_v,(photo IS NOT NULL) AS has_photo FROM employees ORDER BY active DESC, first_name COLLATE NOCASE, last_name COLLATE NOCASE"):
        if not e["active"] and not fired:
            continue
        first = db.q1("SELECT MIN(from_month) m FROM emp_salary WHERE emp_id=?", (e["id"],))["m"]
        if first and first > month and not db.q1("SELECT 1 FROM emp_pay WHERE emp_id=? AND month=? UNION "
                                                 "SELECT 1 FROM emp_month WHERE emp_id=? AND month=?", (e["id"], month, e["id"], month)):
            continue   # bu oyda hali ishlamagan (oylik keyinroq boshlangan)
        rows.append(dict(e, **calc(e["id"], month)))
    tot = {k: sum(r[k] for r in rows) for k in ("base", "kpi", "fine", "accrued", "advance", "paid", "rest")}
    return {"month": month, "rows": rows, "total": tot,
            "fired": db.q1("SELECT COUNT(*) n FROM employees WHERE active=0")["n"]}


@router.post("/api/employees")
async def emp_add(request: Request):
    b = await request.json()
    v = clean(b)
    sal = fnum(b.get("salary"))
    if sal < 0:
        raise HTTPException(400, "Неверный оклад")
    eid = db.ex("INSERT INTO employees(name,last_name,first_name,position,phone,hired,note,active,created_at) VALUES(?,?,?,?,?,?,?,1,?)",
                (v["name"], v["last_name"], v["first_name"], v.get("position", ""), v.get("phone", ""), v.get("hired", ""), v.get("note", ""),
                 datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
    start = (v.get("hired") or "")[:7] or this_month()
    db.ex("INSERT INTO emp_salary(emp_id,from_month,amount) VALUES(?,?,?)", (eid, start, sal))
    return {"id": eid}


# ---------- karta ----------
@router.get("/api/employees/{eid}")
def emp_card(eid: int, month: str = ""):
    month = check_month(month)
    e = emp_or_404(eid)
    sal = db.q("SELECT id,from_month,amount FROM emp_salary WHERE emp_id=? ORDER BY from_month DESC, id DESC", (eid,))
    first = min([x["from_month"] for x in sal] + [r["month"] for r in db.q(
        "SELECT month FROM emp_month WHERE emp_id=? UNION SELECT month FROM emp_pay WHERE emp_id=?", (eid, eid))] + [this_month()])
    hist = [calc(eid, m) for m in reversed(months_between(first, max(this_month(), month)))]
    hist = [h for h in hist if h["accrued"] or h["advance"] or h["paid"]][:36]
    pays = db.q("SELECT id,month,date,kind,amount,note FROM emp_pay WHERE emp_id=? AND month=? ORDER BY date, id", (eid, month))
    return {"emp": e, "salary": sal, "cur_salary": salary_for(eid, this_month()), "month": calc(eid, month),
            "pays": pays, "history": hist,
            "pay_count": db.q1("SELECT COUNT(*) n FROM emp_pay WHERE emp_id=?", (eid,))["n"]}


@router.put("/api/employees/{eid}")
async def emp_edit(eid: int, request: Request):
    emp_or_404(eid)
    b = await request.json()
    v = clean(b, partial=True)
    if v:
        db.ex(f"UPDATE employees SET {', '.join(k + '=?' for k in v)} WHERE id=?", (*v.values(), eid))
    if b.get("salary") is not None and str(b.get("salary")).strip() != "":
        sal = fnum(b["salary"], -1)
        if sal < 0:
            raise HTTPException(400, "Неверный оклад")
        frm = check_month(b.get("salary_from"))
        if abs(salary_for(eid, frm) - sal) > 0.004:
            db.ex("DELETE FROM emp_salary WHERE emp_id=? AND from_month=?", (eid, frm))
            db.ex("INSERT INTO emp_salary(emp_id,from_month,amount) VALUES(?,?,?)", (eid, frm, sal))
    return {"ok": True}


@router.delete("/api/employees/{eid}")
def emp_delete(eid: int):
    """Xodimni butunlay o'chirish: oklad tarixi, oylik KPI/jarima, to'lovlar va rasm bilan birga."""
    if not db.q1("SELECT 1 FROM employees WHERE id=?", (eid,)):
        raise HTTPException(404, "Сотрудник не найден")
    with db._lock:
        c = db.db()
        for t in ("emp_pay", "emp_month", "emp_salary"):
            c.execute(f"DELETE FROM {t} WHERE emp_id=?", (eid,))
        c.execute("DELETE FROM employees WHERE id=?", (eid,))
        c.commit()
    return {"ok": True}


@router.delete("/api/salary-history/{sid}")
def salary_hist_del(sid: int):
    r = db.q1("SELECT emp_id FROM emp_salary WHERE id=?", (sid,))
    if not r:
        raise HTTPException(404, "Не найдено")
    if db.q1("SELECT COUNT(*) n FROM emp_salary WHERE emp_id=?", (r["emp_id"],))["n"] <= 1:
        raise HTTPException(400, "Нельзя удалить единственный оклад — измените его")
    db.ex("DELETE FROM emp_salary WHERE id=?", (sid,))
    return {"ok": True}


@router.put("/api/employees/{eid}/month/{month}")
async def emp_month(eid: int, month: str, request: Request):
    emp_or_404(eid)
    month = check_month(month)
    b = await request.json()
    base = None if b.get("base") in (None, "") else fnum(b["base"], -1)
    kpi, fine = fnum(b.get("kpi")), fnum(b.get("fine"))
    if (base is not None and base < 0) or kpi < 0 or fine < 0:
        raise HTTPException(400, "Суммы не могут быть отрицательными")
    db.ex("""INSERT INTO emp_month(emp_id,month,base,kpi,kpi_note,fine,fine_note) VALUES(?,?,?,?,?,?,?)
             ON CONFLICT(emp_id,month) DO UPDATE SET base=excluded.base, kpi=excluded.kpi, kpi_note=excluded.kpi_note,
             fine=excluded.fine, fine_note=excluded.fine_note""",
          (eid, month, base, kpi, (b.get("kpi_note") or "").strip(), fine, (b.get("fine_note") or "").strip()))
    return calc(eid, month)


# ---------- avans va to'lovlar ----------
def pay_vals(b):
    kind = b.get("kind")
    if kind not in ("advance", "salary"):
        raise HTTPException(400, "Неверный тип выплаты")
    amount = fnum(b.get("amount"))
    if amount <= 0:
        raise HTTPException(400, "Укажите сумму")
    d = (b.get("date") or "").strip() or date.today().isoformat()
    try:
        date.fromisoformat(d)
    except ValueError:
        raise HTTPException(400, "Неверная дата")
    return kind, amount, d, check_month(b.get("month")), (b.get("note") or "").strip()


@router.post("/api/employees/{eid}/pay")
async def pay_add(eid: int, request: Request):
    emp_or_404(eid)
    kind, amount, d, month, note = pay_vals(await request.json())
    pid = db.ex("INSERT INTO emp_pay(emp_id,month,date,kind,amount,note,created_at) VALUES(?,?,?,?,?,?,?)",
                (eid, month, d, kind, amount, note, datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
    return {"id": pid}


@router.put("/api/pay/{pid}")
async def pay_edit(pid: int, request: Request):
    if not db.q1("SELECT 1 FROM emp_pay WHERE id=?", (pid,)):
        raise HTTPException(404, "Не найдено")
    kind, amount, d, month, note = pay_vals(await request.json())
    db.ex("UPDATE emp_pay SET kind=?,amount=?,date=?,month=?,note=? WHERE id=?", (kind, amount, d, month, note, pid))
    return {"ok": True}


@router.delete("/api/pay/{pid}")
def pay_del(pid: int):
    db.ex("DELETE FROM emp_pay WHERE id=?", (pid,))
    return {"ok": True}


# ---------- rasm ----------
@router.put("/api/employees/{eid}/photo")
async def photo_set(eid: int, request: Request):
    emp_or_404(eid)
    b = await request.json()
    m = re.match(r"^data:(image/(jpeg|png|webp));base64,(.+)$", b.get("data") or "", re.S)
    if not m:
        raise HTTPException(400, "Нужен файл изображения")
    try:
        raw = base64.b64decode(m.group(3), validate=True)
    except Exception:
        raise HTTPException(400, "Файл повреждён")
    if len(raw) > PHOTO_MAX:
        raise HTTPException(400, "Слишком большой файл")
    db.ex("UPDATE employees SET photo=?, photo_type=?, photo_v=COALESCE(photo_v,0)+1 WHERE id=?", (raw, m.group(1), eid))
    return {"ok": True}


@router.delete("/api/employees/{eid}/photo")
def photo_del(eid: int):
    db.ex("UPDATE employees SET photo=NULL, photo_type=NULL, photo_v=COALESCE(photo_v,0)+1 WHERE id=?", (eid,))
    return {"ok": True}


@router.get("/api/employees/{eid}/photo")
def photo_get(eid: int):
    with db._lock:
        r = db.db().execute("SELECT photo, photo_type FROM employees WHERE id=?", (eid,)).fetchone()
    if not r or not r["photo"]:
        raise HTTPException(404, "Нет фото")
    return Response(bytes(r["photo"]), media_type=r["photo_type"] or "image/jpeg",
                    headers={"Cache-Control": "private, max-age=86400"})
