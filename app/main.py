"""Ombor veb-ilovasi: genfin'dan o'qiydi va genfin'ga yozadi."""
import os
import secrets
from datetime import date, datetime

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from . import db
from . import core, flow
from .core import balance_usd, direction_id, fnum, get_rate, gf, goods, history_rows, norm_phone
from .genfin import GenfinError
from .pdf import nakl_pdf
from .tgbot import bot, unlink, notify_unlinked

STATIC = os.path.join(os.path.dirname(__file__), "..", "static")
COOKIE = "ombor_session"

app = FastAPI(title="Ombor", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=STATIC), name="static")

@app.exception_handler(flow.FlowError)
async def _flow_err(_, e: flow.FlowError):
    return JSONResponse({"detail": str(e)}, status_code=400)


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
        st = core.staff_by_phone(phone)
        if st:
            raise HTTPException(400, f"Этот номер уже указан у сотрудника «{st[0]['name']}»")
    await gf().update_counterparty(cp_id, {"phone": phone})
    link = db.q1("SELECT * FROM tg_users WHERE counterparty_id=?", (cp_id,))
    if link and link.get("phone") != phone:
        unlink(link["tg_user_id"])  # raqam o'zgardi: eski Telegram akkaunt endi bu mijoz ma'lumotlarini ko'rmasin
        await notify_unlinked(link)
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
def pick_state(nid):
    """Komplektovshikka xabar yuborilishi mumkinmi: sending | no_tg | bot_off."""
    n = db.q1("SELECT picker_id FROM nakls WHERE id=?", (nid,))
    if not (n and db.q1("SELECT 1 FROM tg_users WHERE staff_id=?", (n["picker_id"],))):
        return "no_tg"
    return "sending" if bot.status == "ok" else "bot_off"


@app.post("/api/nakl")
async def create_nakl(request: Request, bg: BackgroundTasks, u=Depends(current_user)):
    """Nakladnoy yig'ishga yuboriladi. genfin'ga komplektovshik tasdiqlagandan keyin yoziladi."""
    nid = await flow.create(await request.json(), u)
    bg.add_task(bot.send_pick, nid)
    n = db.q1("SELECT id,no,total,picker FROM nakls WHERE id=?", (nid,))
    return dict(n, pick=pick_state(nid))


@app.put("/api/nakl/{nid}")
async def update_nakl(nid: int, request: Request, bg: BackgroundTasks, u=Depends(current_user)):
    old = await flow.update(nid, await request.json(), u)
    bg.add_task(bot.send_pick, nid, old)
    n = db.q1("SELECT id,no,total,picker FROM nakls WHERE id=?", (nid,))
    return dict(n, pick=pick_state(nid))


@app.post("/api/nakl/{nid}/cancel")
async def cancel_nakl(nid: int, bg: BackgroundTasks, u=Depends(current_user)):
    old = flow.cancel(nid, u)
    bg.add_task(bot.pick_cancelled, old)
    return {"ok": True}


@app.post("/api/nakl/{nid}/post")
async def post_nakl(nid: int, u=Depends(admin_user)):
    """Administrator komplektovshik o'rniga qo'lda o'tkazadi (masalan, u botga ulanmagan bo'lsa)."""
    n = await flow.post(nid, by=u["name"] + " (вручную)")
    return {"id": n["id"], "no": n["no"], "total": n["total"]}


@app.get("/api/pending")
def pending(u=Depends(current_user)):
    """Yig'ilayotgan nakladnoylar va oxirgi o'tkazilganlar."""
    rows = db.q("SELECT * FROM nakls WHERE status='pending' ORDER BY id DESC")
    done = db.q("SELECT * FROM nakls WHERE status IN ('done','cancelled') AND parent_id IS NULL AND posted_at IS NOT NULL "
                "ORDER BY posted_at DESC LIMIT 30")
    tg = {r["staff_id"] for r in db.q("SELECT staff_id FROM tg_users WHERE staff_id IS NOT NULL")}
    for r in rows + done:
        r["lines"] = db.q("SELECT inventory_id,name,qty,price FROM nakl_lines WHERE nakl_id=? ORDER BY id", (r["id"],))
        r["buys"] = db.q("SELECT inventory_id,name,qty,price,supplier_id,supplier_name FROM nakl_buys WHERE nakl_id=? ORDER BY id", (r["id"],))
        r["picker_tg"] = r.get("picker_id") in tg
        r["mine"] = u["role"] == "admin" or r.get("created_by_id") == u["id"]
    return {"pending": rows, "done": done, "bot": bot.status}


@app.get("/api/nakl/{nid}")
def get_nakl(nid: int, u=Depends(current_user)):
    n = db.q1("SELECT * FROM nakls WHERE id=?", (nid,))
    if not n:
        raise HTTPException(404, "Не найдено")
    n["lines"] = db.q("SELECT name,qty,price FROM nakl_lines WHERE nakl_id=? ORDER BY id", (nid,))
    n["settings"] = {k: v for k, v in db.get_settings().items() if k.startswith(("firm_", "print_"))}
    return n


@app.get("/api/nakl/{nid}/pdf")
async def nakl_pdf_api(nid: int, u=Depends(current_user)):
    n = db.q1("SELECT * FROM nakls WHERE id=?", (nid,))
    if not n:
        raise HTTPException(404, "Не найдено")
    lines = db.q("SELECT name,qty,price FROM nakl_lines WHERE nakl_id=? ORDER BY id", (nid,))
    try:
        bal = await balance_usd(n["client_id"])
    except Exception:
        bal = None
    pdf = nakl_pdf(n, lines, db.get_settings(), bal)
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="Nakladnoy_{n["no"]}.pdf"'})


@app.get("/api/nakls")
def list_nakls(date_from: str = "", date_to: str = "", u=Depends(current_user)):
    return db.q("SELECT * FROM nakls WHERE date>=? AND date<=? AND COALESCE(status,'done')='done' ORDER BY id DESC LIMIT 500",
                (date_from or "0000", date_to or "9999"))


# ---------- hisobotlar ----------
@app.get("/api/reports")
def reports(mode: str = "day", day: str = "", month: str = "", manager: str = "", u=Depends(current_user)):
    if u["role"] != "admin" and not u["can_reports"]:
        raise HTTPException(403, "Нет доступа к отчётам")
    if mode == "month":
        m = month or date.today().strftime("%Y-%m")
        rows = db.q("SELECT * FROM nakls WHERE substr(date,1,7)=? AND COALESCE(status,'done')='done' ORDER BY date", (m,))
    else:
        d = day or date.today().isoformat()
        rows = db.q("SELECT * FROM nakls WHERE date=? AND COALESCE(status,'done')='done' ORDER BY id", (d,))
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


# ---------- sozlamalar ----------
EDITABLE = set(db.DEFAULTS) - {"nakl_counter", "calc_counter", "allow_negative"} | {"api_url", "api_key", "tg_token"}


@app.get("/api/settings")
async def get_settings(u=Depends(admin_user)):
    s = db.get_settings()
    s["api_key"] = mask(s.get("api_key") or os.environ.get("GENFIN_API_KEY", ""))
    s["tg_token"] = mask(s.get("tg_token") or "")
    s["api_url"] = s.get("api_url") or os.environ.get("GENFIN_API_URL", "https://genfin.upgrow.uz/api")
    return {"settings": s, "tg": bot.info(),
            "tg_users": db.q("SELECT t.tg_user_id,t.tg_name,t.lang,t.counterparty_id,COALESCE(s.name,t.cp_name) AS cp_name,"
                             "t.phone,t.linked_at,t.role FROM tg_users t LEFT JOIN staff s ON s.id=t.staff_id "
                             "WHERE t.counterparty_id IS NOT NULL OR t.staff_id IS NOT NULL ORDER BY t.role IS NOT NULL DESC, cp_name"),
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
    if link and (link.get("counterparty_id") or link.get("staff_id")):
        unlink(tg_user_id)
        await notify_unlinked(link)
    return {"ok": True}


@app.get("/api/check")
async def check(u=Depends(admin_user)):
    info = await gf().check()
    info["direction_found"] = bool(info.get("ok") and await direction_id())
    return info


async def check_staff_phone(phone, sid=None):
    """Bitta raqam faqat bitta odamda: boshqa xodimda ham, genfin kontragentida ham bo'lmasin."""
    for st in core.staff_by_phone(phone):
        if st["id"] != sid:
            raise HTTPException(400, f"Этот номер уже указан у сотрудника «{st['name']}»")
    cps = await core.find_by_phone(phone, force=True)
    if cps:
        raise HTTPException(400, f"Этот номер уже указан у контрагента «{cps[0].get('name', '')}»")


async def staff_unlink(sid):
    for link in db.q("SELECT * FROM tg_users WHERE staff_id=?", (sid,)):
        unlink(link["tg_user_id"])
        await notify_unlinked(link)


@app.post("/api/staff")
async def add_staff(request: Request, u=Depends(admin_user)):
    b = await request.json()
    name = (b.get("name") or "").strip()
    if b.get("kind") not in ("manager", "picker") or not name:
        raise HTTPException(400, "Неверные данные")
    if core.staff_by_name(b["kind"], name):
        raise HTTPException(400, "Сотрудник с таким именем уже есть")
    raw = (b.get("phone") or "").strip()
    phone = norm_phone(raw)
    if raw and not phone:
        raise HTTPException(400, "Неверный номер телефона")
    if phone:
        await check_staff_phone(phone)
    return {"id": db.ex("INSERT INTO staff(kind,name,phone) VALUES(?,?,?)", (b["kind"], name, phone))}


@app.put("/api/staff/{sid}")
async def edit_staff(sid: int, request: Request, u=Depends(admin_user)):
    st = core.staff(sid)
    if not st:
        raise HTTPException(404, "Не найдено")
    b = await request.json()
    raw = (b.get("phone") or "").strip()
    phone = norm_phone(raw)
    if raw and not phone:
        raise HTTPException(400, "Неверный номер телефона")
    if phone:
        await check_staff_phone(phone, sid)
    db.ex("UPDATE staff SET phone=? WHERE id=?", (phone, sid))
    if phone != (st.get("phone") or ""):
        await staff_unlink(sid)   # raqam o'zgardi: eski Telegram akkaunt uziladi
    return {"phone": phone}


@app.delete("/api/staff/{sid}")
async def del_staff(sid: int, u=Depends(admin_user)):
    if db.q1("SELECT 1 FROM nakls WHERE status='pending' AND picker_id=?", (sid,)):
        raise HTTPException(400, "У комплектовщика есть несобранные накладные — сначала передайте их другому")
    db.ex("UPDATE staff SET active=0 WHERE id=?", (sid,))
    await staff_unlink(sid)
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
    role = b.get("role") if b.get("role") in ("admin", "manager") else "manager"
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
