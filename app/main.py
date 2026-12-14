"""Ombor veb-ilovasi: genfin'dan o'qiydi va genfin'ga yozadi."""
import os
import secrets
from datetime import date, datetime

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from . import db
from .core import balance_usd, fnum, get_rate, gf, history_rows, norm_phone, to_usd
from .genfin import GenfinError
from .pdf import nakl_pdf
from .tgbot import bot, unlink

STATIC = os.path.join(os.path.dirname(__file__), "..", "static")
COOKIE = "ombor_session"

app = FastAPI(title="Ombor", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=STATIC), name="static")

@app.exception_handler(GenfinError)
async def _gf_err(_, e: GenfinError):
    msg = {401: "Неверный или отозванный API-ключ genfin", 402: "Подписка genfin истекла",
           403: "Нет доступа в genfin (ключ только для чтения или лимит тарифа)", 429: "Лимит запросов genfin, повторите через минуту"}
    return JSONResponse({"detail": msg.get(e.status, "Ошибка genfin"), "genfin": e.detail}, status_code=502)


# ---------- birinchi ishga tushish ----------
@app.on_event("startup")
def _startup():
    db.db()
    if not db.q1("SELECT id FROM users"):
        user = os.environ.get("ADMIN_USER", "admin")
        pw = os.environ.get("ADMIN_PASSWORD") or secrets.token_urlsafe(9)
        db.ex("INSERT INTO users(username,name,password_hash,role,can_edit_price,can_reports) VALUES(?,?,?,?,1,1)",
              (user, "Администратор", db.hash_password(pw), "admin"))
        if not os.environ.get("ADMIN_PASSWORD"):
            print(f"*** Admin yaratildi: login={user} parol={pw}", flush=True)


@app.on_event("startup")
async def _bot_start():
    await bot.reload()


@app.on_event("shutdown")
async def _bot_stop():
    await bot.stop()


# ---------- avtorizatsiya ----------
def current_user(request: Request):
    tok = request.cookies.get(COOKIE)
    u = tok and db.q1("SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=? AND u.active=1", (tok,))
    if not u:
        raise HTTPException(401, "Нужно войти")
    u.pop("password_hash", None)
    return u


def admin_user(u=Depends(current_user)):
    if u["role"] != "admin":
        raise HTTPException(403, "Только для администратора")
    return u


@app.post("/api/login")
async def login(request: Request, response: Response):
    b = await request.json()
    u = db.q1("SELECT * FROM users WHERE username=? AND active=1", (b.get("username", "").strip(),))
    if not u or not db.check_password(b.get("password", ""), u["password_hash"]):
        raise HTTPException(401, "Неверный логин или пароль")
    tok = secrets.token_urlsafe(32)
    db.ex("INSERT INTO sessions(token,user_id) VALUES(?,?)", (tok, u["id"]))
    secure = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    response.set_cookie(COOKIE, tok, httponly=True, samesite="lax", secure=secure, max_age=60 * 60 * 24 * 30)
    return {"ok": True}


@app.post("/api/logout")
def logout(request: Request, response: Response):
    db.ex("DELETE FROM sessions WHERE token=?", (request.cookies.get(COOKIE, ""),))
    response.delete_cookie(COOKIE)
    return {"ok": True}


# ---------- yordamchilar ----------
SECRETS = ("api_key", "tg_token")


def mask(v):
    return (v[:8] + "…" + v[-4:]) if v else ""


async def direction_id():
    name = (db.get_settings().get("direction_name") or "").strip().lower()
    if not name:
        return None
    for d in await gf().directions():
        if d.get("name", "").strip().lower() == name:
            return d["id"]
    return None


async def goods(force=False):
    rate = await get_rate()
    groups = {r["inventory_id"]: r["grp"] for r in db.q("SELECT * FROM groups")}
    out = []
    for it in await gf().inventory(force):
        name = it.get("name", "")
        cur = it.get("currency") or "UZS"
        out.append({
            "id": it["id"], "name": name, "sku": it.get("sku") or "",
            "qty": fnum(it.get("quantity")), "unit": it.get("unit_name") or "",
            "price": round(to_usd(it.get("sale_price"), cur, rate), 4),
            "cost": round(to_usd(it.get("unit_price"), cur, rate), 4),
            "group": groups.get(it["id"]) or (name.split()[0] if name.split() else "Разное"),
        })
    out.sort(key=lambda x: (x["group"].lower(), x["name"].lower()))
    return out


# ---------- sahifalar ----------
@app.get("/")
def index(request: Request):
    tok = request.cookies.get(COOKIE)
    if not (tok and db.q1("SELECT 1 FROM sessions WHERE token=?", (tok,))):
        return RedirectResponse("/login")
    return FileResponse(os.path.join(STATIC, "index.html"))


@app.get("/login")
def login_page():
    return FileResponse(os.path.join(STATIC, "login.html"))


@app.get("/print/{nakl_id}")
def print_page(nakl_id: int, u=Depends(current_user)):
    return FileResponse(os.path.join(STATIC, "print.html"))


# ---------- asosiy ma'lumotlar ----------
@app.get("/api/bootstrap")
async def bootstrap(u=Depends(current_user)):
    s = db.get_settings()
    for k in SECRETS:
        s.pop(k, None)
    staff = db.q("SELECT id,kind,name FROM staff WHERE active=1 ORDER BY name")
    return {
        "me": u, "settings": s, "rate": await get_rate(), "demo": gf().demo,
        "staff": staff, "projects": db.q("SELECT id,name,client_id FROM projects WHERE active=1 ORDER BY name"),
    }


@app.get("/api/counterparties")
async def counterparties(force: int = 0, u=Depends(current_user)):
    rows = await gf().counterparties(bool(force))
    tg = {r["counterparty_id"] for r in db.q("SELECT counterparty_id FROM tg_users WHERE counterparty_id IS NOT NULL")}
    return [{"id": c["id"], "name": c.get("name", ""), "type": c.get("counterparty_type"), "phone": c.get("phone") or "",
             "tg": c["id"] in tg}
            for c in sorted(rows, key=lambda c: c.get("name", "").lower())]


@app.put("/api/counterparties/{cp_id}/phone")
async def set_phone(cp_id: int, request: Request, u=Depends(current_user)):
    """Kontragent telefonini genfin'da o'zgartirish. Bitta raqam faqat bitta kontragentda bo'lishi mumkin."""
    b = await request.json()
    raw = (b.get("phone") or "").strip()
    phone = norm_phone(raw)
    if raw and not phone:
        raise HTTPException(400, "Неверный номер телефона")
    rows = await gf().counterparties(True)
    cp = next((c for c in rows if c["id"] == cp_id), None)
    if not cp:
        raise HTTPException(404, "Контрагент не найден")
    if phone:
        other = next((c for c in rows if c["id"] != cp_id and norm_phone(c.get("phone")) == phone), None)
        if other:
            raise HTTPException(400, f"Этот номер уже указан у контрагента «{other.get('name', '')}»")
    await gf().update_counterparty(cp_id, {"phone": phone})
    link = db.q1("SELECT * FROM tg_users WHERE counterparty_id=?", (cp_id,))
    if link and link.get("phone") != phone:
        unlink(link["tg_user_id"])  # raqam o'zgardi: eski Telegram akkaunt endi bu mijoz ma'lumotlarini ko'rmasin
        if bot.status == "ok":
            try:
                from .tgbot import tr
                await bot.send(link["chat_id"], tr(link.get("lang"), "unlinked"), reply_markup={"remove_keyboard": True})
            except Exception:
                pass
    return {"phone": phone, "tg": bool(link and link.get("phone") == phone)}


@app.get("/api/goods")
async def goods_api(force: int = 0, u=Depends(current_user)):
    return await goods(bool(force))


@app.get("/api/balance/{cp_id}")
async def balance(cp_id: int, u=Depends(current_user)):
    """Musbat = kontragent bizdan qarz, manfiy = biz undan qarz (USD)."""
    return {"usd": await balance_usd(cp_id), "rate": await get_rate()}


@app.get("/api/history/{cp_id}")
async def history(cp_id: int, u=Depends(current_user)):
    return await history_rows(cp_id)


# ---------- nakladnoy ----------
@app.post("/api/nakl")
async def create_nakl(request: Request, bg: BackgroundTasks, u=Depends(current_user)):
    b = await request.json()
    kind = b.get("kind", "sale")
    lines = [l for l in b.get("lines", []) if fnum(l.get("qty")) > 0]
    if not b.get("client_id"):
        raise HTTPException(400, "Не выбран контрагент")
    if not lines:
        raise HTTPException(400, "Накладная пустая")
    s = db.get_settings()
    inv = {g["id"]: g for g in await goods()}
    if kind == "sale":
        for l in lines:
            g = inv.get(l.get("inventory_id"))
            if not g:
                raise HTTPException(400, f"Товар не найден в genfin: {l.get('name')}")
            if not u["can_edit_price"] and abs(fnum(l.get("price")) - g["price"]) > 0.005:
                raise HTTPException(403, "У вас нет права менять цену")
            if s.get("allow_negative") != "1" and fnum(l.get("qty")) > g["qty"]:
                raise HTTPException(400, f"Не хватает на складе: {g['name']} (есть {g['qty']:g})")
    no = str(db.next_counter("nakl_counter"))
    parts = [f"Накладная № {no}"]
    for label, key in (("Проект", "project"), ("Менеджер", "manager"), ("Комплектовщик", "picker"), ("Расчёт", "engineer")):
        if b.get(key):
            parts.append(f"{label}: {b[key]}")
    if b.get("comment"):
        parts.append(b["comment"])
    payload = {
        "date": b.get("date") or date.today().isoformat(),
        "transfer": "we_gave" if kind == "sale" else "they_gave",
        "counterparty": b["client_id"], "currency": "USD", "description": " | ".join(parts),
        "items": [{"inventory": l.get("inventory_id"), "name": l["name"], "quantity": f"{fnum(l['qty']):.2f}",
                   "price": f"{fnum(l['price']):.2f}"} for l in lines],
    }
    did = await direction_id()
    if did:
        payload["direction"] = did
    try:
        ob = await gf().create_obligation(payload)
    except Exception:
        # genfin rad etsa, raqam behuda ketmasin
        if db.get_settings().get("nakl_counter") == str(int(no) + 1):
            db.set_settings({"nakl_counter": no})
        raise
    total = sum(fnum(l["qty"]) * fnum(l["price"]) for l in lines)
    nid = db.ex("""INSERT INTO nakls(no,date,kind,client_id,client_name,obligation_id,total,currency,project,manager,picker,engineer,calc_id,comment,created_by,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (no, payload["date"], kind, b["client_id"], b.get("client_name", ""), (ob or {}).get("id"), total, "USD",
                 b.get("project", ""), b.get("manager", ""), b.get("picker", ""), b.get("engineer", ""), b.get("calc_id"),
                 b.get("comment", ""), u["name"], datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
    for l in lines:
        g = inv.get(l.get("inventory_id")) or {}
        db.ex("INSERT INTO nakl_lines(nakl_id,inventory_id,name,qty,price,cost) VALUES(?,?,?,?,?,?)",
              (nid, l.get("inventory_id"), l["name"], fnum(l["qty"]), fnum(l["price"]), g.get("cost", 0)))
    if b.get("calc_id") and kind == "sale":
        db.ex("UPDATE calcs SET status='sold', nakl_no=? WHERE id=?", (no, b["calc_id"]))
    if b.get("project") and not db.q1("SELECT 1 FROM projects WHERE name=? AND active=1", (b["project"],)):
        db.ex("INSERT INTO projects(name,client_id) VALUES(?,?)", (b["project"], b["client_id"]))
    tg = "none"
    if kind == "sale" and db.q1("SELECT 1 FROM tg_users WHERE counterparty_id=?", (b["client_id"],)):
        tg = "sending" if bot.status == "ok" else "bot_off"
        bg.add_task(bot.send_nakl, nid)   # javobni kutib o'tirmaymiz: PDF va Telegram fon rejimida
    return {"id": nid, "no": no, "obligation_id": (ob or {}).get("id"), "total": total, "tg": tg}


@app.get("/api/nakl/{nid}")
def get_nakl(nid: int, u=Depends(current_user)):
    n = db.q1("SELECT * FROM nakls WHERE id=?", (nid,))
    if not n:
        raise HTTPException(404, "Не найдено")
    n["lines"] = db.q("SELECT name,qty,price FROM nakl_lines WHERE nakl_id=?", (nid,))
    n["settings"] = {k: v for k, v in db.get_settings().items() if k.startswith(("firm_", "print_"))}
    return n


@app.get("/api/nakl/{nid}/pdf")
async def nakl_pdf_api(nid: int, u=Depends(current_user)):
    n = db.q1("SELECT * FROM nakls WHERE id=?", (nid,))
    if not n:
        raise HTTPException(404, "Не найдено")
    lines = db.q("SELECT name,qty,price FROM nakl_lines WHERE nakl_id=?", (nid,))
    try:
        bal = await balance_usd(n["client_id"])
    except Exception:
        bal = None
    pdf = nakl_pdf(n, lines, db.get_settings(), bal)
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="Nakladnoy_{n["no"]}.pdf"'})


@app.get("/api/nakls")
def list_nakls(date_from: str = "", date_to: str = "", u=Depends(current_user)):
    return db.q("SELECT * FROM nakls WHERE date>=? AND date<=? ORDER BY id DESC LIMIT 500",
                (date_from or "0000", date_to or "9999"))


# ---------- hisobotlar ----------
@app.get("/api/reports")
def reports(mode: str = "day", day: str = "", month: str = "", manager: str = "", u=Depends(current_user)):
    if u["role"] != "admin" and not u["can_reports"]:
        raise HTTPException(403, "Нет доступа к отчётам")
    if mode == "month":
        m = month or date.today().strftime("%Y-%m")
        rows = db.q("SELECT * FROM nakls WHERE substr(date,1,7)=? ORDER BY date", (m,))
    else:
        d = day or date.today().isoformat()
        rows = db.q("SELECT * FROM nakls WHERE date=? ORDER BY id", (d,))
    if manager:
        rows = [r for r in rows if r["manager"] == manager]
    for r in rows:
        ls = db.q("SELECT qty,price,cost FROM nakl_lines WHERE nakl_id=?", (r["id"],))
        r["profit"] = sum(l["qty"] * (l["price"] - (l["cost"] or 0)) for l in ls) if r["kind"] == "sale" else 0
    return rows


# ---------- hisob-kitoblar (KPI) ----------
@app.get("/api/calcs")
def calcs(month: str = "", engineer: str = "", u=Depends(current_user)):
    m = month or date.today().strftime("%Y-%m")
    rows = db.q("SELECT * FROM calcs WHERE substr(date,1,7)=? ORDER BY id DESC", (m,))
    if engineer:
        rows = [r for r in rows if r["engineer"] == engineer]
    for r in rows:
        r["lines"] = db.q("SELECT inventory_id,name,qty,price FROM calc_lines WHERE calc_id=?", (r["id"],))
    return rows


@app.post("/api/calcs")
async def save_calc(request: Request, u=Depends(current_user)):
    b = await request.json()
    lines = [l for l in b.get("lines", []) if fnum(l.get("qty")) > 0]
    if not lines:
        raise HTTPException(400, "Расчёт пустой")
    total = sum(fnum(l["qty"]) * fnum(l["price"]) for l in lines)
    if b.get("id"):
        cid = int(b["id"])
        db.ex("""UPDATE calcs SET engineer=?,client_id=?,client_name=?,project=?,system_type=?,area=?,comment=?,total=? WHERE id=?""",
              (b.get("engineer", ""), b.get("client_id"), b.get("client_name", ""), b.get("project", ""), b.get("system_type", ""),
               b.get("area", ""), b.get("comment", ""), total, cid))
        db.ex("DELETE FROM calc_lines WHERE calc_id=?", (cid,))
    else:
        no = "Р-" + str(db.next_counter("calc_counter"))
        cid = db.ex("""INSERT INTO calcs(no,date,engineer,client_id,client_name,project,system_type,area,comment,total,created_by)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                    (no, date.today().isoformat(), b.get("engineer", ""), b.get("client_id"), b.get("client_name", ""),
                     b.get("project", ""), b.get("system_type", ""), b.get("area", ""), b.get("comment", ""), total, u["name"]))
    for l in lines:
        db.ex("INSERT INTO calc_lines(calc_id,inventory_id,name,qty,price) VALUES(?,?,?,?,?)",
              (cid, l.get("inventory_id"), l["name"], fnum(l["qty"]), fnum(l["price"])))
    return db.q1("SELECT * FROM calcs WHERE id=?", (cid,))


@app.patch("/api/calcs/{cid}")
async def calc_status(cid: int, request: Request, u=Depends(current_user)):
    b = await request.json()
    if b.get("status") in ("wait", "sold", "refused"):
        db.ex("UPDATE calcs SET status=? WHERE id=?", (b["status"], cid))
    return {"ok": True}


# ---------- xarid so'rovlari ----------
@app.post("/api/purchase-requests")
async def purchase_requests(request: Request, u=Depends(current_user)):
    b = await request.json()
    n = 0
    for r in b.get("rows", []):
        if fnum(r.get("qty")) > 0:
            db.ex("INSERT INTO purchase_reqs(date,inventory_id,name,qty,supplier,price,client_name,created_by) VALUES(?,?,?,?,?,?,?,?)",
                  (date.today().isoformat(), r.get("inventory_id"), r.get("name"), fnum(r["qty"]), r.get("supplier", ""),
                   fnum(r.get("price")), b.get("client_name", ""), u["name"]))
            n += 1
    return {"saved": n}


@app.get("/api/purchase-requests")
def purchase_list(u=Depends(current_user)):
    return db.q("SELECT * FROM purchase_reqs ORDER BY id DESC LIMIT 300")


# ---------- sozlamalar ----------
EDITABLE = set(db.DEFAULTS) - {"nakl_counter", "calc_counter"} | {"api_url", "api_key", "tg_token"}


@app.get("/api/settings")
async def get_settings(u=Depends(admin_user)):
    s = db.get_settings()
    s["api_key"] = mask(s.get("api_key") or os.environ.get("GENFIN_API_KEY", ""))
    s["tg_token"] = mask(s.get("tg_token") or "")
    s["api_url"] = s.get("api_url") or os.environ.get("GENFIN_API_URL", "https://genfin.upgrow.uz/api")
    return {"settings": s, "tg": bot.info(),
            "tg_users": db.q("SELECT tg_user_id,tg_name,lang,counterparty_id,cp_name,phone,linked_at FROM tg_users "
                             "WHERE counterparty_id IS NOT NULL ORDER BY cp_name"),
            "users": db.q("SELECT id,username,name,role,can_edit_price,can_reports,active FROM users ORDER BY id"),
            "staff": db.q("SELECT * FROM staff WHERE active=1 ORDER BY kind,name"),
            "projects": db.q("SELECT * FROM projects WHERE active=1 ORDER BY name")}


@app.put("/api/settings")
async def put_settings(request: Request, u=Depends(admin_user)):
    b = await request.json()
    vals = {k: v for k, v in b.items() if k in EDITABLE}
    for k in SECRETS:   # yashirilgan (…) qiymat qaytib kelsa, eskisi qoladi
        if k in vals and "…" in vals[k]:
            vals.pop(k)
    if "api_key" in vals and not vals["api_key"].strip():
        vals.pop("api_key")
    if "tg_token" in vals:
        vals["tg_token"] = vals["tg_token"].strip()
    db.set_settings(vals)
    await bot.reload()
    return {"ok": True}


@app.get("/api/tg")
async def tg_info(u=Depends(admin_user)):
    return bot.info()


@app.delete("/api/tg/users/{tg_user_id}")
async def tg_unlink(tg_user_id: int, u=Depends(admin_user)):
    link = db.q1("SELECT * FROM tg_users WHERE tg_user_id=?", (tg_user_id,))
    if link and link.get("counterparty_id"):
        unlink(tg_user_id)
        if bot.status == "ok":
            try:
                from .tgbot import tr
                await bot.send(link["chat_id"], tr(link.get("lang"), "unlinked"), reply_markup={"remove_keyboard": True})
            except Exception:
                pass
    return {"ok": True}


@app.get("/api/check")
async def check(u=Depends(admin_user)):
    info = await gf().check()
    info["direction_found"] = bool(info.get("ok") and await direction_id())
    return info


@app.post("/api/staff")
async def add_staff(request: Request, u=Depends(admin_user)):
    b = await request.json()
    if b.get("kind") not in ("manager", "picker", "engineer", "supplier") or not b.get("name", "").strip():
        raise HTTPException(400, "Неверные данные")
    return {"id": db.ex("INSERT INTO staff(kind,name) VALUES(?,?)", (b["kind"], b["name"].strip()))}


@app.delete("/api/staff/{sid}")
def del_staff(sid: int, u=Depends(admin_user)):
    db.ex("UPDATE staff SET active=0 WHERE id=?", (sid,))
    return {"ok": True}


@app.post("/api/projects")
async def add_project(request: Request, u=Depends(current_user)):
    b = await request.json()
    name = (b.get("name") or "").strip()
    if not name:
        raise HTTPException(400, "Пустое название")
    return {"id": db.ex("INSERT INTO projects(name,client_id) VALUES(?,?)", (name, b.get("client_id")))}


@app.delete("/api/projects/{pid}")
def del_project(pid: int, u=Depends(admin_user)):
    db.ex("UPDATE projects SET active=0 WHERE id=?", (pid,))
    return {"ok": True}


@app.post("/api/users")
async def save_user(request: Request, u=Depends(admin_user)):
    b = await request.json()
    role = b.get("role") if b.get("role") in ("admin", "manager", "engineer") else "manager"
    if b.get("id"):
        uid = int(b["id"])
        db.ex("UPDATE users SET name=?,role=?,can_edit_price=?,can_reports=?,active=? WHERE id=?",
              (b.get("name", ""), role, int(bool(b.get("can_edit_price"))), int(bool(b.get("can_reports"))),
               int(b.get("active", 1)), uid))
        if b.get("password"):
            db.ex("UPDATE users SET password_hash=? WHERE id=?", (db.hash_password(b["password"]), uid))
            db.ex("DELETE FROM sessions WHERE user_id=?", (uid,))
        return {"id": uid}
    if not b.get("username") or not b.get("password") or len(b["password"]) < 6:
        raise HTTPException(400, "Нужны логин и пароль (не короче 6 символов)")
    if db.q1("SELECT 1 FROM users WHERE username=?", (b["username"].strip(),)):
        raise HTTPException(400, "Такой логин уже есть")
    return {"id": db.ex("INSERT INTO users(username,name,password_hash,role,can_edit_price,can_reports) VALUES(?,?,?,?,?,?)",
                        (b["username"].strip(), b.get("name") or b["username"], db.hash_password(b["password"]), role,
                         int(bool(b.get("can_edit_price", 1))), int(bool(b.get("can_reports")))))}


@app.post("/api/password")
async def change_password(request: Request, u=Depends(current_user)):
    b = await request.json()
    row = db.q1("SELECT password_hash FROM users WHERE id=?", (u["id"],))
    if not db.check_password(b.get("old", ""), row["password_hash"]):
        raise HTTPException(400, "Старый пароль неверный")
    if len(b.get("new", "")) < 6:
        raise HTTPException(400, "Новый пароль не короче 6 символов")
    db.ex("UPDATE users SET password_hash=? WHERE id=?", (db.hash_password(b["new"]), u["id"]))
    return {"ok": True}


@app.put("/api/groups/{inv_id}")
async def set_group(inv_id: int, request: Request, u=Depends(admin_user)):
    b = await request.json()
    g = (b.get("group") or "").strip()
    if g:
        db.ex("INSERT INTO groups(inventory_id,grp) VALUES(?,?) ON CONFLICT(inventory_id) DO UPDATE SET grp=excluded.grp", (inv_id, g))
    else:
        db.ex("DELETE FROM groups WHERE inventory_id=?", (inv_id,))
    return {"ok": True}


@app.get("/healthz")
def healthz():
    return {"ok": True, "time": datetime.now().isoformat(timespec="seconds")}
