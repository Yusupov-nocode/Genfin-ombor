"""Mijozlar uchun Telegram bot.

Mijoz botga kiradi, tilni tanlaydi va telefon raqamini yuboradi. Raqam genfin'dagi kontragent telefoniga mos
kelsa, u o'sha kontragentga bog'lanadi. Keyin u qarzini va olgan tovarlarini ko'ra oladi, sotuv nakladnoysi
o'tkazilganda esa unga nakladnoyning PDF fayli boradi.

Bot serverning o'zida "long polling" bilan ishlaydi: webhook va qo'shimcha port kerak emas.
"""
import asyncio
import logging
import os
from datetime import date, datetime, timedelta
from html import escape

import httpx

from . import core, db
from .pdf import money, nakl_pdf, qty

log = logging.getLogger("ombor.tg")
API_BASE = os.environ.get("TELEGRAM_API_BASE", "https://api.telegram.org").rstrip("/")

T = {
    "uz": {
        "choose_lang": "Tilni tanlang / Выберите язык:",
        "ask_phone": "Ro'yxatdan o'tish uchun pastdagi «📱 Telefon raqamni yuborish» tugmasini bosing.",
        "btn_phone": "📱 Telefon raqamni yuborish",
        "only_own": "Iltimos, faqat o'z raqamingizni pastdagi tugma orqali yuboring.",
        "not_found": "Kechirasiz, {phone} raqami bizning ro'yxatda topilmadi. Iltimos, menejerga murojaat qiling.",
        "many": "{phone} raqami bir nechta kontragentda turibdi. Iltimos, menejerga murojaat qiling.",
        "taken": "Bu kontragent boshqa Telegram akkauntga bog'langan. Iltimos, menejerga murojaat qiling.",
        "welcome": "✅ Xush kelibsiz, <b>{name}</b>!\nEndi tovar olganingizda nakladnoy shu yerga keladi. Pastdagi tugmalar orqali qarzingizni va olgan tovarlaringizni ko'rishingiz mumkin.",
        "relink": "Ma'lumotlaringiz o'zgargan. Iltimos, qaytadan ro'yxatdan o'ting.",
        "btn_debt": "💰 Qarzim", "btn_goods": "📦 Olgan tovarlarim", "btn_lang": "🌐 Til / Язык",
        "debt_pos": "Qarzingiz: <b>{usd} $</b> (≈ {uzs} so'm)",
        "debt_neg": "Sizning haqqingiz (oldindan to'lov): <b>{usd} $</b> (≈ {uzs} so'm)",
        "debt_zero": "Qarzingiz yo'q ✅",
        "rate_note": "⚠️ So'mdagi summa taxminiy kurs (1 $ = {rate} so'm) bo'yicha. Aniq summani menejerdan so'rang.",
        "as_of": "Holat: {dt}",
        "period": "Qaysi davr uchun?",
        "p_month": "Shu oy", "p_3m": "3 oy", "p_year": "Shu yil", "p_all": "Hammasi",
        "no_goods": "Bu davrda olingan tovarlar yo'q.",
        "doc": "Hujjat", "returned": "qaytarildi", "total": "Jami",
        "period_total": "Davr uchun jami: {n} ta hujjat, <b>{usd} $</b> (≈ {uzs} so'm)",
        "truncated": "Faqat oxirgi {n} ta hujjat ko'rsatildi. To'liq ro'yxat uchun qisqaroq davrni tanlang yoki menejerga murojaat qiling.",
        "nakl_caption": "📄 Nakladnoy № {no}, {date}\nSumma: <b>{usd} $</b> (≈ {uzs} so'm)\nUmumiy qarzingiz: <b>{debt} $</b> (≈ {debt_uzs} so'm)",
        "nakl_caption_nodebt": "📄 Nakladnoy № {no}, {date}\nSumma: <b>{usd} $</b> (≈ {uzs} so'm)",
        "error": "Kechirasiz, hozir ma'lumotni olib bo'lmadi. Birozdan keyin qayta urinib ko'ring.",
        "unlinked": "Sizning akkauntingiz kontragentdan uzildi. Qaytadan ro'yxatdan o'tish uchun /start bosing.",
    },
    "ru": {
        "choose_lang": "Tilni tanlang / Выберите язык:",
        "ask_phone": "Чтобы зарегистрироваться, нажмите кнопку «📱 Отправить номер телефона» внизу.",
        "btn_phone": "📱 Отправить номер телефона",
        "only_own": "Пожалуйста, отправьте свой номер кнопкой внизу.",
        "not_found": "Извините, номер {phone} не найден в нашем списке. Пожалуйста, обратитесь к менеджеру.",
        "many": "Номер {phone} указан у нескольких контрагентов. Пожалуйста, обратитесь к менеджеру.",
        "taken": "Этот контрагент уже привязан к другому аккаунту Telegram. Пожалуйста, обратитесь к менеджеру.",
        "welcome": "✅ Добро пожаловать, <b>{name}</b>!\nТеперь при получении товара накладная будет приходить сюда. Кнопками внизу можно посмотреть долг и полученные товары.",
        "relink": "Ваши данные изменились. Пожалуйста, зарегистрируйтесь заново.",
        "btn_debt": "💰 Мой долг", "btn_goods": "📦 Мои покупки", "btn_lang": "🌐 Til / Язык",
        "debt_pos": "Ваш долг: <b>{usd} $</b> (≈ {uzs} сум)",
        "debt_neg": "Ваша переплата (аванс): <b>{usd} $</b> (≈ {uzs} сум)",
        "debt_zero": "Долга нет ✅",
        "rate_note": "⚠️ Сумма в сумах — по примерному курсу (1 $ = {rate} сум). Точную сумму уточните у менеджера.",
        "as_of": "На {dt}",
        "period": "За какой период?",
        "p_month": "Этот месяц", "p_3m": "3 месяца", "p_year": "Этот год", "p_all": "Всё время",
        "no_goods": "За этот период покупок нет.",
        "doc": "Документ", "returned": "возврат", "total": "Итого",
        "period_total": "Итого за период: {n} док., <b>{usd} $</b> (≈ {uzs} сум)",
        "truncated": "Показаны только последние {n} документов. Выберите период короче или обратитесь к менеджеру.",
        "nakl_caption": "📄 Накладная № {no}, {date}\nСумма: <b>{usd} $</b> (≈ {uzs} сум)\nВаш общий долг: <b>{debt} $</b> (≈ {debt_uzs} сум)",
        "nakl_caption_nodebt": "📄 Накладная № {no}, {date}\nСумма: <b>{usd} $</b> (≈ {uzs} сум)",
        "error": "Извините, сейчас не удалось получить данные. Попробуйте чуть позже.",
        "unlinked": "Ваш аккаунт отвязан от контрагента. Чтобы зарегистрироваться заново, нажмите /start.",
    },
}
MAX_DOCS_MSG = 8      # nechta xabarga bo'lib yuborish mumkin
MSG_LIMIT = 3800      # Telegram chegarasi 4096 belgi


def tr(lang, key, **kw):
    return T.get(lang or "uz", T["uz"])[key].format(**kw)


def uzs(usd, rate):
    return money(round(usd * rate), 0)


def fdate(d):
    d = str(d or "")
    return ".".join(reversed(d.split("-"))) if d else ""


class TgError(Exception):
    def __init__(self, code, desc):
        super().__init__(f"telegram {code}: {desc}")
        self.code = code
        self.desc = desc


class Bot:
    def __init__(self):
        self.token = ""
        self.task = None
        self.username = ""
        self.status = "off"     # off | starting | ok | error
        self.error = ""
        self.client = httpx.AsyncClient(timeout=60)

    # ---------- Telegram API ----------
    async def call(self, method, files=None, **params):
        url = f"{API_BASE}/bot{self.token}/{method}"
        if files:
            r = await self.client.post(url, data={k: str(v) for k, v in params.items()}, files=files)
        else:
            r = await self.client.post(url, json=params)
        try:
            data = r.json()
        except ValueError:
            raise TgError(r.status_code, r.text[:200])
        if not data.get("ok"):
            raise TgError(data.get("error_code", r.status_code), data.get("description", ""))
        return data.get("result")

    async def send(self, chat_id, text, **kw):
        return await self.call("sendMessage", chat_id=chat_id, text=text, parse_mode="HTML", disable_web_page_preview=True, **kw)

    # ---------- ishga tushirish / to'xtatish ----------
    def info(self):
        return {"status": self.status, "username": self.username, "error": self.error}

    async def reload(self):
        token = (db.get_settings().get("tg_token") or "").strip()
        if token == self.token and self.task and not self.task.done():
            return
        await self.stop()
        self.token = token
        if token:
            self.status, self.error = "starting", ""
            self.task = asyncio.create_task(self._run())

    async def stop(self):
        if self.task:
            self.task.cancel()
            try:
                await self.task
            except (asyncio.CancelledError, Exception):
                pass
        self.task, self.status, self.username = None, "off", ""

    async def _run(self):
        offset, delay = 0, 5
        while True:
            try:
                if not self.username:
                    me = await self.call("getMe")
                    self.username = me.get("username", "")
                    await self.call("deleteWebhook")
                ups = await self.call("getUpdates", offset=offset, timeout=25, allowed_updates=["message", "callback_query"])
                self.status, self.error, delay = "ok", "", 5
                for u in ups or []:
                    offset = max(offset, u["update_id"] + 1)
                    try:
                        await self.handle(u)
                    except Exception as e:  # bitta xabardagi xato botni to'xtatmasin
                        log.exception("tg update failed: %s", e)
            except asyncio.CancelledError:
                raise
            except TgError as e:
                self.status, self.error = "error", f"{e.code}: {e.desc}"
                if e.code in (401, 404):   # kalit noto'g'ri — urinib o'tirmaymiz
                    self.error = "Неверный токен бота"
                    return
                await asyncio.sleep(delay)
                delay = min(delay * 2, 120)
            except Exception as e:
                self.status, self.error = "error", str(e)[:200] or type(e).__name__
                await asyncio.sleep(delay)
                delay = min(delay * 2, 120)

    # ---------- foydalanuvchilar ----------
    @staticmethod
    def user(uid):
        return db.q1("SELECT * FROM tg_users WHERE tg_user_id=?", (uid,))

    @staticmethod
    def save_user(uid, **vals):
        if not db.q1("SELECT 1 FROM tg_users WHERE tg_user_id=?", (uid,)):
            db.ex("INSERT INTO tg_users(tg_user_id) VALUES(?)", (uid,))
        for k, v in vals.items():
            db.ex(f"UPDATE tg_users SET {k}=? WHERE tg_user_id=?", (v, uid))

    def menu(self, lang):
        return {"keyboard": [[{"text": tr(lang, "btn_debt")}, {"text": tr(lang, "btn_goods")}], [{"text": tr(lang, "btn_lang")}]],
                "resize_keyboard": True, "is_persistent": True}

    def phone_kb(self, lang):
        return {"keyboard": [[{"text": tr(lang, "btn_phone"), "request_contact": True}]], "resize_keyboard": True, "one_time_keyboard": True}

    async def ask_lang(self, chat_id):
        kb = {"inline_keyboard": [[{"text": "🇺🇿 O'zbekcha", "callback_data": "lang:uz"}, {"text": "🇷🇺 Русский", "callback_data": "lang:ru"}]]}
        await self.send(chat_id, T["uz"]["choose_lang"], reply_markup=kb)

    async def linked_cp(self, u):
        """Bog'langan kontragentni qaytaradi; genfin'da telefoni o'zgargan yoki o'chirilgan bo'lsa, bog'lanishni uzadi."""
        if not u or not u.get("counterparty_id"):
            return None
        cp = await core.counterparty(u["counterparty_id"])
        if not cp or core.norm_phone(cp.get("phone")) != u.get("phone"):
            unlink(u["tg_user_id"])
            await self.send(u["chat_id"], tr(u.get("lang"), "relink"), reply_markup=self.phone_kb(u.get("lang")))
            return None
        return cp

    # ---------- xabarlarni qayta ishlash ----------
    async def handle(self, upd):
        if "callback_query" in upd:
            return await self.on_callback(upd["callback_query"])
        m = upd.get("message") or {}
        frm, chat = m.get("from") or {}, m.get("chat") or {}
        if not frm or chat.get("type") != "private":
            return
        uid, chat_id = frm["id"], chat["id"]
        name = " ".join(x for x in (frm.get("first_name"), frm.get("last_name")) if x) or frm.get("username", "")
        self.save_user(uid, chat_id=chat_id, tg_name=name)
        u = self.user(uid)
        lang = u.get("lang")
        text = (m.get("text") or "").strip()

        if m.get("contact"):
            return await self.on_contact(u, m["contact"])
        if text.startswith("/start") or not lang:
            if u.get("counterparty_id") and lang:
                return await self.send(chat_id, tr(lang, "welcome", name=escape(u.get("cp_name") or "")), reply_markup=self.menu(lang))
            return await self.ask_lang(chat_id)
        if text in (T["uz"]["btn_lang"], T["ru"]["btn_lang"]) or text == "/lang":
            return await self.ask_lang(chat_id)
        if not u.get("counterparty_id"):
            return await self.send(chat_id, tr(lang, "ask_phone"), reply_markup=self.phone_kb(lang))
        if text in (T["uz"]["btn_debt"], T["ru"]["btn_debt"]) or text == "/qarz":
            return await self.show_debt(u)
        if text in (T["uz"]["btn_goods"], T["ru"]["btn_goods"]) or text == "/tovarlar":
            kb = {"inline_keyboard": [[{"text": tr(lang, k), "callback_data": "hist:" + k[2:]} for k in ("p_month", "p_3m")],
                                      [{"text": tr(lang, k), "callback_data": "hist:" + k[2:]} for k in ("p_year", "p_all")]]}
            return await self.send(chat_id, tr(lang, "period"), reply_markup=kb)
        await self.send(chat_id, tr(lang, "welcome", name=escape(u.get("cp_name") or "")), reply_markup=self.menu(lang))

    async def on_callback(self, cq):
        uid = cq["from"]["id"]
        data = cq.get("data") or ""
        try:
            await self.call("answerCallbackQuery", callback_query_id=cq["id"])
        except TgError:
            pass
        u = self.user(uid)
        if not u:
            return
        if data.startswith("lang:"):
            lang = "ru" if data == "lang:ru" else "uz"
            self.save_user(uid, lang=lang)
            u["lang"] = lang
            if u.get("counterparty_id"):
                return await self.send(u["chat_id"], tr(lang, "welcome", name=escape(u.get("cp_name") or "")), reply_markup=self.menu(lang))
            return await self.send(u["chat_id"], tr(lang, "ask_phone"), reply_markup=self.phone_kb(lang))
        if data.startswith("hist:") and u.get("counterparty_id"):
            return await self.show_history(u, data[5:])

    async def on_contact(self, u, contact):
        lang, chat_id = u.get("lang") or "uz", u["chat_id"]
        if contact.get("user_id") != u["tg_user_id"]:
            return await self.send(chat_id, tr(lang, "only_own"), reply_markup=self.phone_kb(lang))
        phone = core.norm_phone(contact.get("phone_number"))
        try:
            found = await core.find_by_phone(phone, force=True)
        except Exception:
            return await self.send(chat_id, tr(lang, "error"))
        if not found:
            return await self.send(chat_id, tr(lang, "not_found", phone=escape(phone or "?")), reply_markup=self.phone_kb(lang))
        if len(found) > 1:
            return await self.send(chat_id, tr(lang, "many", phone=escape(phone)))
        cp = found[0]
        other = db.q1("SELECT tg_user_id FROM tg_users WHERE counterparty_id=? AND tg_user_id<>?", (cp["id"], u["tg_user_id"]))
        if other:
            return await self.send(chat_id, tr(lang, "taken"))
        self.save_user(u["tg_user_id"], counterparty_id=cp["id"], cp_name=cp.get("name", ""), phone=phone,
                       linked_at=datetime.now().strftime("%Y-%m-%d %H:%M"))
        await self.send(chat_id, tr(lang, "welcome", name=escape(cp.get("name", ""))), reply_markup=self.menu(lang))
        await self.show_debt(self.user(u["tg_user_id"]))

    # ---------- qarz va tarix ----------
    async def debt_text(self, lang, bal, rate):
        if bal > 0.005:
            line = tr(lang, "debt_pos", usd=money(bal), uzs=uzs(bal, rate))
        elif bal < -0.005:
            line = tr(lang, "debt_neg", usd=money(-bal), uzs=uzs(-bal, rate))
        else:
            return tr(lang, "debt_zero")
        return line + "\n\n" + tr(lang, "rate_note", rate=money(rate, 0))

    async def show_debt(self, u):
        lang = u.get("lang") or "uz"
        cp = await self.linked_cp(u)
        if not cp:
            return
        try:
            bal, rate = await core.balance_usd(cp["id"]), await core.get_rate()
        except Exception:
            return await self.send(u["chat_id"], tr(lang, "error"))
        txt = f"💰 <b>{escape(cp.get('name', ''))}</b>\n{await self.debt_text(lang, bal, rate)}\n\n<i>{tr(lang, 'as_of', dt=datetime.now().strftime('%d.%m.%Y %H:%M'))}</i>"
        await self.send(u["chat_id"], txt, reply_markup=self.menu(lang))

    async def show_history(self, u, period):
        lang = u.get("lang") or "uz"
        cp = await self.linked_cp(u)
        if not cp:
            return
        today = date.today()
        since = {"month": today.replace(day=1), "3m": today - timedelta(days=92), "year": today.replace(month=1, day=1)}.get(period)
        try:
            rows, rate = await core.history_rows(cp["id"]), await core.get_rate()
        except Exception:
            return await self.send(u["chat_id"], tr(lang, "error"))
        docs = {}
        for r in rows:
            if not r["items"] or (since and str(r["date"]) < since.isoformat()):
                continue
            docs.setdefault(r["oid"], []).append(r)
        if not docs:
            return await self.send(u["chat_id"], tr(lang, "no_goods"), reply_markup=self.menu(lang))
        blocks, grand = [], 0.0
        for oid, its in docs.items():
            title = (its[0]["doc"].split("|")[0].strip() or f"{tr(lang, 'doc')} #{oid}")
            ret = its[0]["transfer"] != "we_gave"
            s = sum(x["sum"] for x in its)
            grand += s
            head = f"📄 <b>{fdate(its[0]['date'])}</b> — {escape(title)}" + (f" ({tr(lang, 'returned')})" if ret else "")
            foot = f"{tr(lang, 'total')}: <b>{money(s)} $</b>"
            body = []
            for x in its:
                line = f"• {escape(x['name'])} — {qty(x['qty'])} × {money(x['price'])} = {money(x['qty'] * x['price'])} $"
                if len(head) + sum(len(y) + 1 for y in body) + len(line) + len(foot) + 10 > MSG_LIMIT:
                    body.append("…")   # juda uzun hujjat: qolgan qatorlar qisqartiriladi
                    break
                body.append(line)
            blocks.append("\n".join([head, *body, foot]))
        msgs, cur, shown = [], "", 0
        for b in blocks:
            if cur and len(cur) + len(b) + 2 > MSG_LIMIT:
                msgs.append(cur)
                cur = ""
                if len(msgs) >= MAX_DOCS_MSG:
                    break
            cur = (cur + "\n\n" + b) if cur else b
            shown += 1
        else:
            if cur:
                msgs.append(cur)
        tail = tr(lang, "period_total", n=len(docs), usd=money(grand), uzs=uzs(grand, rate)) + "\n" + tr(lang, "rate_note", rate=money(rate, 0))
        if shown < len(docs):
            tail = tr(lang, "truncated", n=shown) + "\n\n" + tail
        msgs.append(tail)
        for i, t in enumerate(msgs):
            await self.send(u["chat_id"], t, reply_markup=self.menu(lang) if i == len(msgs) - 1 else None)

    # ---------- nakladnoy yuborish ----------
    async def send_nakl(self, nid: int):
        """Sotuv nakladnoysi o'tkazilgandan keyin chaqiriladi. Natija nakls.tg_status ga yoziladi."""
        n = db.q1("SELECT * FROM nakls WHERE id=?", (nid,))
        if not n or n["kind"] != "sale":
            return
        u = db.q1("SELECT * FROM tg_users WHERE counterparty_id=?", (n["client_id"],))
        status = "нет Telegram"
        try:
            if u and self.status == "ok":
                cp = await self.linked_cp(u)
                if cp:
                    lang = u.get("lang") or "uz"
                    lines = db.q("SELECT name,qty,price FROM nakl_lines WHERE nakl_id=?", (nid,))
                    settings = db.get_settings()
                    rate = await core.get_rate()
                    try:
                        bal = await core.balance_usd(n["client_id"], force=True)
                    except Exception:
                        bal = None
                    pdf = nakl_pdf(n, lines, settings, bal)
                    kw = dict(no=escape(str(n["no"])), date=fdate(n["date"]), usd=money(n["total"]), uzs=uzs(n["total"], rate))
                    if bal is not None:
                        cap = tr(lang, "nakl_caption", debt=money(bal), debt_uzs=uzs(bal, rate), **kw)
                    else:
                        cap = tr(lang, "nakl_caption_nodebt", **kw)
                    cap += "\n\n" + tr(lang, "rate_note", rate=money(rate, 0))
                    await self.call("sendDocument", chat_id=u["chat_id"], caption=cap, parse_mode="HTML",
                                    files={"document": (f"Nakladnoy_{n['no']}.pdf", pdf, "application/pdf")})
                    status = "отправлено"
            elif u:
                status = "бот не работает"
        except TgError as e:
            status = "ошибка: " + (e.desc or str(e.code))[:80]
            if e.code == 403:   # mijoz botni bloklagan
                status = "клиент заблокировал бота"
        except Exception as e:
            log.exception("send_nakl failed")
            status = "ошибка: " + str(e)[:80]
        db.ex("UPDATE nakls SET tg_status=? WHERE id=?", (status, nid))


def unlink(tg_user_id: int):
    db.ex("UPDATE tg_users SET counterparty_id=NULL, cp_name=NULL, phone=NULL, linked_at=NULL WHERE tg_user_id=?", (tg_user_id,))


bot = Bot()
