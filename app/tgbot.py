"""Mijozlar va xodimlar uchun Telegram bot.

Mijoz botga kiradi, tilni tanlaydi va telefon raqamini yuboradi. Raqam genfin'dagi kontragent telefoniga mos
kelsa, u o'sha kontragentga bog'lanadi. Keyin u qarzini va olgan tovarlarini ko'ra oladi, sotuv nakladnoysi
o'tkazilganda esa unga nakladnoyning PDF fayli boradi.

Xodimlar (menejer, komplektovshik) ham shu botga o'z raqami bilan ulanadi: raqam dasturdagi «Справочники»da
ko'rsatilgan bo'lishi kerak. Komplektovshikka yig'ish uchun nakladnoy keladi va u «Yuk jo'natildi» tugmasini bosadi —
shundan keyingina sotuv genfin'ga yoziladi. Menejer sotuvlarini, mijozlari qarzini va kutilayotgan nakladnoylarni ko'radi.

Bot serverning o'zida "long polling" bilan ishlaydi: webhook va qo'shimcha port kerak emas.
"""
import asyncio
import json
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
        "unlinked": "Sizning akkauntingiz uzildi. Qaytadan ro'yxatdan o'tish uchun /start bosing.",
        "staff_welcome": "✅ Xush kelibsiz, <b>{name}</b> ({role})!\n{hint}",
        "role_manager": "menejer", "role_picker": "komplektovshik",
        "hint_manager": "Yuk jo'natilganda sizga xabar keladi. Pastdagi tugmalar orqali sotuvlaringizni, mijozlaringiz qarzini va jo'natilmagan nakladnoylarni ko'rasiz.",
        "hint_picker": "Yig'ish kerak bo'lgan nakladnoylar shu yerga keladi. Yukni yig'ib jo'natgach, nakladnoy ostidagi tugmani bosing.",
        "staff_taken": "Bu xodim boshqa Telegram akkauntga ulangan. Administratorga murojaat qiling.",
        "btn_sales": "📊 Sotuvlarim", "btn_cdebt": "💰 Mijozlarim qarzi", "btn_pending": "⏳ Kutilayotganlar",
        "btn_pick": "📦 Yig'ish kerak",
        "pick_sale": "📦 <b>Yig'ish uchun</b>: nakladnoy № {no}\nMijoz: <b>{client}</b>\nMenejer: {manager}\nPozitsiyalar: {n}, jami {usd} $",
        "pick_purchase": "📥 <b>Qabul qilish uchun</b>: kirim № {no}\nYetkazib beruvchi: <b>{client}</b>\nMenejer: {manager}\nPozitsiyalar: {n}, jami {usd} $",
        "pick_buys": "⚠️ Omborda yetmaydi — yetkazib beruvchidan olinadi:",
        "pick_hint_sale": "Yukni yig'ib jo'natgach, pastdagi tugmani bosing.",
        "pick_hint_purchase": "Tovarni qabul qilib bo'lgach, pastdagi tugmani bosing.",
        "btn_ship": "✅ Yuk jo'natildi", "btn_recv": "📥 Qabul qilindi",
        "btn_yes_ship": "✅ Ha, № {no} jo'natildi", "btn_yes_recv": "✅ Ha, № {no} qabul qilindi", "btn_no": "↩ Yo'q, qaytish",
        "st_shipped": "✅ Jo'natildi: {dt}", "st_received": "📥 Qabul qilindi: {dt}", "st_cancelled": "❌ Nakladnoy bekor qilindi",
        "st_updated": "♻️ Nakladnoy o'zgartirildi — yangisini pastda ko'ring", "st_reassigned": "↪️ Nakladnoy boshqa komplektovshikka berildi",
        "st_posting": "⏳ genfin'ga yozilmoqda…",
        "post_fail": "❌ № {no} genfin'ga o'tmadi: {err}\nMenejerga xabar berildi. Keyinroq tugmani qayta bosib ko'ring.",
        "not_yours": "Bu nakladnoy sizga tegishli emas yoki allaqachon yopilgan.",
        "mgr_shipped": "✅ Nakladnoy № {no} — <b>{client}</b> jo'natildi.\nKomplektovshik: {picker}, {dt}\nSumma: <b>{usd} $</b>",
        "mgr_received": "📥 Kirim № {no} — <b>{client}</b> qabul qilindi.\nKomplektovshik: {picker}, {dt}\nSumma: <b>{usd} $</b>",
        "mgr_bought": "Avval kirim qilindi:",
        "mgr_fail": "❌ Nakladnoy № {no} — <b>{client}</b> genfin'ga o'tmadi: {err}\nDasturda tekshiring.",
        "pick_none": "Hozircha yig'ish kerak bo'lgan nakladnoy yo'q ✅",
        "pick_list": "Yig'ish kerak: {n} ta nakladnoy. Ochish uchun bosing:",
        "s_today": "Bugun", "s_month": "Shu oy", "s_prev": "O'tgan oy",
        "sales_none": "Bu davrda sotuv yo'q.",
        "sales_head": "📊 <b>Sotuvlarim</b> — {period}",
        "sales_total": "Jami: {n} ta nakladnoy, <b>{usd} $</b> (≈ {uzs} so'm)",
        "cdebt_head": "💰 <b>Mijozlaringiz qarzi</b>",
        "cdebt_none": "Siz sotgan mijozlarda qarz yo'q ✅",
        "cdebt_total": "Jami qarz: <b>{usd} $</b> (≈ {uzs} so'm)",
        "cdebt_adv": "oldindan to'lov",
        "pending_none": "Jo'natilmagan nakladnoy yo'q ✅",
        "pending_head": "⏳ <b>Jo'natilmagan nakladnoylar</b>",
        "k_sale": "sotuv", "k_purchase": "kirim", "picker": "komplektovshik",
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
        "unlinked": "Ваш аккаунт отключён. Чтобы зарегистрироваться заново, нажмите /start.",
        "staff_welcome": "✅ Добро пожаловать, <b>{name}</b> ({role})!\n{hint}",
        "role_manager": "менеджер", "role_picker": "комплектовщик",
        "hint_manager": "Когда груз отправят, вам придёт сообщение. Кнопками внизу можно посмотреть свои продажи, долги своих клиентов и неотправленные накладные.",
        "hint_picker": "Сюда будут приходить накладные на сборку. Собрав и отправив груз, нажмите кнопку под накладной.",
        "staff_taken": "Этот сотрудник уже привязан к другому аккаунту Telegram. Обратитесь к администратору.",
        "btn_sales": "📊 Мои продажи", "btn_cdebt": "💰 Долги моих клиентов", "btn_pending": "⏳ Ожидают отправки",
        "btn_pick": "📦 Нужно собрать",
        "pick_sale": "📦 <b>На сборку</b>: накладная № {no}\nКлиент: <b>{client}</b>\nМенеджер: {manager}\nПозиций: {n}, итого {usd} $",
        "pick_purchase": "📥 <b>На приёмку</b>: приход № {no}\nПоставщик: <b>{client}</b>\nМенеджер: {manager}\nПозиций: {n}, итого {usd} $",
        "pick_buys": "⚠️ Не хватает на складе — берём у поставщика:",
        "pick_hint_sale": "Собрав и отправив груз, нажмите кнопку ниже.",
        "pick_hint_purchase": "Приняв товар, нажмите кнопку ниже.",
        "btn_ship": "✅ Груз отправлен", "btn_recv": "📥 Товар принят",
        "btn_yes_ship": "✅ Да, № {no} отправлен", "btn_yes_recv": "✅ Да, № {no} принят", "btn_no": "↩ Нет, назад",
        "st_shipped": "✅ Отправлено: {dt}", "st_received": "📥 Принято: {dt}", "st_cancelled": "❌ Накладная отменена",
        "st_updated": "♻️ Накладная изменена — новая ниже", "st_reassigned": "↪️ Накладная передана другому комплектовщику",
        "st_posting": "⏳ записывается в genfin…",
        "post_fail": "❌ № {no} не проведена в genfin: {err}\nМенеджеру сообщено. Попробуйте нажать кнопку позже.",
        "not_yours": "Эта накладная не ваша или уже закрыта.",
        "mgr_shipped": "✅ Накладная № {no} — <b>{client}</b> отправлена.\nКомплектовщик: {picker}, {dt}\nСумма: <b>{usd} $</b>",
        "mgr_received": "📥 Приход № {no} — <b>{client}</b> принят.\nКомплектовщик: {picker}, {dt}\nСумма: <b>{usd} $</b>",
        "mgr_bought": "Перед этим оприходовано:",
        "mgr_fail": "❌ Накладная № {no} — <b>{client}</b> не проведена в genfin: {err}\nПроверьте в программе.",
        "pick_none": "Сейчас нет накладных на сборку ✅",
        "pick_list": "Нужно собрать: {n} накл. Нажмите, чтобы открыть:",
        "s_today": "Сегодня", "s_month": "Этот месяц", "s_prev": "Прошлый месяц",
        "sales_none": "За этот период продаж нет.",
        "sales_head": "📊 <b>Мои продажи</b> — {period}",
        "sales_total": "Итого: {n} накл., <b>{usd} $</b> (≈ {uzs} сум)",
        "cdebt_head": "💰 <b>Долги ваших клиентов</b>",
        "cdebt_none": "У ваших клиентов долгов нет ✅",
        "cdebt_total": "Общий долг: <b>{usd} $</b> (≈ {uzs} сум)",
        "cdebt_adv": "аванс",
        "pending_none": "Неотправленных накладных нет ✅",
        "pending_head": "⏳ <b>Неотправленные накладные</b>",
        "k_sale": "продажа", "k_purchase": "приход", "picker": "комплектовщик",
    },
}
MAX_DOCS_MSG = 8      # nechta xabarga bo'lib yuborish mumkin
MSG_LIMIT = 3800      # Telegram chegarasi 4096 belgi


def tr(lang, key, **kw):
    return T.get(lang or "uz", T["uz"])[key].format(**kw)


def uzs(usd, rate):
    return money(round(usd * rate), 0)


def now_s():
    return datetime.now().strftime("%d.%m.%Y %H:%M")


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

    def menu(self, lang, role=None):
        if role == "manager":
            rows = [[tr(lang, "btn_sales"), tr(lang, "btn_cdebt")], [tr(lang, "btn_pending"), tr(lang, "btn_lang")]]
        elif role == "picker":
            rows = [[tr(lang, "btn_pick")], [tr(lang, "btn_lang")]]
        else:
            rows = [[tr(lang, "btn_debt"), tr(lang, "btn_goods")], [tr(lang, "btn_lang")]]
        return {"keyboard": [[{"text": t} for t in r] for r in rows], "resize_keyboard": True, "is_persistent": True}

    async def greet(self, u, lang):
        if u.get("staff_id"):
            st = core.staff(u["staff_id"])
            if st:
                role = st["kind"]
                return await self.send(u["chat_id"], tr(lang, "staff_welcome", name=escape(st["name"]), role=tr(lang, "role_" + role),
                                                        hint=tr(lang, "hint_" + role)), reply_markup=self.menu(lang, role))
        return await self.send(u["chat_id"], tr(lang, "welcome", name=escape(u.get("cp_name") or "")), reply_markup=self.menu(lang))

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

    async def linked_staff(self, u):
        """Bog'langan xodim; dasturda o'chirilgan yoki raqami o'zgargan bo'lsa, bog'lanish uziladi."""
        if not u or not u.get("staff_id"):
            return None
        st = core.staff(u["staff_id"])
        if not st or core.norm_phone(st.get("phone")) != u.get("phone"):
            unlink(u["tg_user_id"])
            await self.send(u["chat_id"], tr(u.get("lang"), "relink"), reply_markup=self.phone_kb(u.get("lang")))
            return None
        return st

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
            if (u.get("counterparty_id") or u.get("staff_id")) and lang:
                return await self.greet(u, lang)
            return await self.ask_lang(chat_id)
        if text in (T["uz"]["btn_lang"], T["ru"]["btn_lang"]) or text == "/lang":
            return await self.ask_lang(chat_id)
        if u.get("staff_id"):
            return await self.on_staff_text(u, text)
        if not u.get("counterparty_id"):
            return await self.send(chat_id, tr(lang, "ask_phone"), reply_markup=self.phone_kb(lang))
        if text in (T["uz"]["btn_debt"], T["ru"]["btn_debt"]) or text == "/qarz":
            return await self.show_debt(u)
        if text in (T["uz"]["btn_goods"], T["ru"]["btn_goods"]) or text == "/tovarlar":
            kb = {"inline_keyboard": [[{"text": tr(lang, k), "callback_data": "hist:" + k[2:]} for k in ("p_month", "p_3m")],
                                      [{"text": tr(lang, k), "callback_data": "hist:" + k[2:]} for k in ("p_year", "p_all")]]}
            return await self.send(chat_id, tr(lang, "period"), reply_markup=kb)
        await self.greet(u, lang)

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
            if u.get("counterparty_id") or u.get("staff_id"):
                return await self.greet(u, lang)
            return await self.send(u["chat_id"], tr(lang, "ask_phone"), reply_markup=self.phone_kb(lang))
        if data.startswith("hist:") and u.get("counterparty_id"):
            return await self.show_history(u, data[5:])
        if u.get("staff_id"):
            return await self.on_staff_callback(u, cq, data)

    async def on_contact(self, u, contact):
        lang, chat_id = u.get("lang") or "uz", u["chat_id"]
        if contact.get("user_id") != u["tg_user_id"]:
            return await self.send(chat_id, tr(lang, "only_own"), reply_markup=self.phone_kb(lang))
        phone = core.norm_phone(contact.get("phone_number"))
        try:
            found = await core.find_by_phone(phone, force=True)
        except Exception:
            return await self.send(chat_id, tr(lang, "error"))
        staff = core.staff_by_phone(phone)
        if len(staff) > 1 or (staff and found):
            return await self.send(chat_id, tr(lang, "many", phone=escape(phone)))
        if staff:
            st = staff[0]
            if db.q1("SELECT 1 FROM tg_users WHERE staff_id=? AND tg_user_id<>?", (st["id"], u["tg_user_id"])):
                return await self.send(chat_id, tr(lang, "staff_taken"))
            self.save_user(u["tg_user_id"], staff_id=st["id"], role=st["kind"], phone=phone, counterparty_id=None, cp_name=None,
                           linked_at=datetime.now().strftime("%Y-%m-%d %H:%M"))
            return await self.greet(self.user(u["tg_user_id"]), lang)
        if not found:
            return await self.send(chat_id, tr(lang, "not_found", phone=escape(phone or "?")), reply_markup=self.phone_kb(lang))
        if len(found) > 1:
            return await self.send(chat_id, tr(lang, "many", phone=escape(phone)))
        cp = found[0]
        other = db.q1("SELECT tg_user_id FROM tg_users WHERE counterparty_id=? AND tg_user_id<>?", (cp["id"], u["tg_user_id"]))
        if other:
            return await self.send(chat_id, tr(lang, "taken"))
        self.save_user(u["tg_user_id"], counterparty_id=cp["id"], cp_name=cp.get("name", ""), phone=phone, staff_id=None, role=None,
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

    # ---------- xodimlar: menyu ----------
    async def send_long(self, chat_id, blocks, lang, role, sep="\n"):
        """Bloklarni 4096 belgidan oshirmay bir nechta xabarga bo'lib yuboradi; oxirgisiga menyu qo'yiladi."""
        msgs, cur = [], ""
        for b in blocks:
            if cur and len(cur) + len(b) + len(sep) > MSG_LIMIT:
                msgs.append(cur)
                cur = ""
            cur = (cur + sep + b) if cur else b
        if cur:
            msgs.append(cur)
        msgs = msgs[:MAX_DOCS_MSG]
        for i, t in enumerate(msgs):
            await self.send(chat_id, t, reply_markup=self.menu(lang, role) if i == len(msgs) - 1 else None)

    async def on_staff_text(self, u, text):
        lang = u.get("lang") or "uz"
        st = await self.linked_staff(u)
        if not st:
            return
        is_ = lambda k: text in (T["uz"][k], T["ru"][k])
        if st["kind"] == "picker":
            if is_("btn_pick"):
                return await self.show_pick_list(u, st)
        elif st["kind"] == "manager":
            if is_("btn_sales"):
                kb = {"inline_keyboard": [[{"text": tr(lang, "s_" + k), "callback_data": "sales:" + k} for k in ("today", "month", "prev")]]}
                return await self.send(u["chat_id"], tr(lang, "period"), reply_markup=kb)
            if is_("btn_cdebt"):
                return await self.show_client_debts(u, st)
            if is_("btn_pending"):
                return await self.show_pending(u, st)
        await self.greet(u, lang)

    async def on_staff_callback(self, u, cq, data):
        lang = u.get("lang") or "uz"
        st = await self.linked_staff(u)
        if not st:
            return
        act, _, arg = data.partition(":")
        if act == "sales" and st["kind"] == "manager":
            return await self.show_sales(u, st, arg)
        if act in ("open", "ship", "shipok", "shipno") and st["kind"] == "picker":
            try:
                nid = int(arg)
            except ValueError:
                return
            n = db.q1("SELECT * FROM nakls WHERE id=?", (nid,))
            if not n or n.get("status") != "pending" or n.get("picker_id") != st["id"]:
                return await self.send(u["chat_id"], tr(lang, "not_yours"), reply_markup=self.menu(lang, "picker"))
            msg = cq.get("message") or {}
            if act == "open":
                return await self.send_pick(nid)
            if act == "ship":
                yes = "btn_yes_ship" if n["kind"] == "sale" else "btn_yes_recv"
                kb = {"inline_keyboard": [[{"text": tr(lang, yes, no=n["no"]), "callback_data": f"shipok:{nid}"}],
                                          [{"text": tr(lang, "btn_no"), "callback_data": f"shipno:{nid}"}]]}
                return await self.edit_kb(msg, kb)
            if act == "shipno":
                return await self.edit_kb(msg, self.pick_kb(lang, n))
            # shipok: genfin'ga o'tkazamiz
            from . import flow
            await self.edit_kb(msg, {"inline_keyboard": [[{"text": tr(lang, "st_posting"), "callback_data": "noop"}]]})
            try:
                await flow.post(nid, by=f"{st['name']} (Telegram)")
            except flow.FlowError as e:
                await self.edit_kb(msg, self.pick_kb(lang, n))
                await self.send(u["chat_id"], tr(lang, "post_fail", no=escape(str(n["no"])), err=escape(str(e))),
                                reply_markup=self.menu(lang, "picker"))
                await self.notify_manager(n, "mgr_fail", err=escape(str(e)))

    async def edit_kb(self, msg, kb):
        if not msg.get("message_id"):
            return
        try:
            await self.call("editMessageReplyMarkup", chat_id=msg["chat"]["id"], message_id=msg["message_id"], reply_markup=kb)
        except TgError:
            pass

    # ---------- komplektovshik ----------
    def pick_kb(self, lang, n):
        return {"inline_keyboard": [[{"text": tr(lang, "btn_ship" if n["kind"] == "sale" else "btn_recv"), "callback_data": f"ship:{n['id']}"}]]}

    def pick_caption(self, lang, n, lines, buys):
        key = "pick_sale" if n["kind"] == "sale" else "pick_purchase"
        cap = tr(lang, key, no=escape(str(n["no"])), client=escape(n.get("client_name") or ""), manager=escape(n.get("manager") or "—"),
                 n=len(lines), usd=money(n.get("total") or 0))
        if buys:
            rows = [f"• {escape(b['supplier_name'] or '')}: {escape(b['name'])} — {qty(b['qty'])}" for b in buys]
            part = "\n\n" + tr(lang, "pick_buys")
            for r in rows:
                if len(cap) + len(part) + len(r) > 850:
                    part += "\n…"
                    break
                part += "\n" + r
            cap += part
        hint = tr(lang, "pick_hint_sale" if n["kind"] == "sale" else "pick_hint_purchase")
        if n.get("comment") and len(cap) + len(n["comment"]) < 900:
            cap += "\n\n💬 " + escape(n["comment"])
        return cap + "\n\n" + hint

    async def send_pick(self, nid: int, old: dict = None):
        """Nakladnoyni komplektovshikka yuboradi (yangi yoki o'zgartirilgan). Natija nakls.pick_status ga yoziladi."""
        n = db.q1("SELECT * FROM nakls WHERE id=?", (nid,))
        if not n:
            return
        if old and old.get("pick_msg"):
            key = "st_reassigned" if old.get("picker_id") != n.get("picker_id") else "st_updated"
            await self.close_pick(old, key)
        elif n.get("pick_msg") and self.status == "ok":
            try:   # qayta yuborilmoqda: eski xabardagi tugma olib tashlanadi, faqat yangisi ishlaydi
                await self.call("editMessageReplyMarkup", chat_id=n["pick_chat"], message_id=n["pick_msg"], reply_markup={"inline_keyboard": []})
            except TgError:
                pass
        db.ex("UPDATE nakls SET pick_chat=NULL, pick_msg=NULL WHERE id=?", (nid,))
        if n.get("status") != "pending":
            return
        link = db.q1("SELECT * FROM tg_users WHERE staff_id=?", (n.get("picker_id"),))
        status = "нет Telegram"
        try:
            if link and self.status == "ok":
                lang = link.get("lang") or "uz"
                lines = db.q("SELECT name,qty,price FROM nakl_lines WHERE nakl_id=? ORDER BY id", (nid,))
                buys = db.q("SELECT * FROM nakl_buys WHERE nakl_id=? ORDER BY id", (nid,))
                pdf = nakl_pdf(n, lines, db.get_settings(), None)
                m = await self.call("sendDocument", chat_id=link["chat_id"], caption=self.pick_caption(lang, n, lines, buys), parse_mode="HTML",
                                    reply_markup=json.dumps(self.pick_kb(lang, n)),
                                    files={"document": (f"Nakladnoy_{n['no']}.pdf", pdf, "application/pdf")})
                db.ex("UPDATE nakls SET pick_chat=?, pick_msg=? WHERE id=?", (link["chat_id"], (m or {}).get("message_id"), nid))
                status = "отправлено"
            elif link:
                status = "бот не работает"
        except TgError as e:
            status = "комплектовщик заблокировал бота" if e.code == 403 else "ошибка: " + (e.desc or str(e.code))[:80]
        except Exception as e:
            log.exception("send_pick failed")
            status = "ошибка: " + str(e)[:80]
        db.ex("UPDATE nakls SET pick_status=? WHERE id=?", (status, nid))

    async def close_pick(self, n, key, **kw):
        """Komplektovshikdagi xabarni yopadi: tugmani olib, holatini yozadi."""
        if not n.get("pick_msg") or self.status != "ok":
            return
        link = db.q1("SELECT lang FROM tg_users WHERE chat_id=?", (n.get("pick_chat"),)) or {}
        lang = link.get("lang") or "uz"
        cap = f"📄 № {escape(str(n['no']))} — {escape(n.get('client_name') or '')}\n\n{tr(lang, key, **kw)}"
        try:
            await self.call("editMessageCaption", chat_id=n["pick_chat"], message_id=n["pick_msg"], caption=cap, parse_mode="HTML",
                            reply_markup={"inline_keyboard": []})
        except TgError:
            pass

    async def pick_cancelled(self, n):
        await self.close_pick(n, "st_cancelled")

    async def show_pick_list(self, u, st):
        lang = u.get("lang") or "uz"
        rows = db.q("SELECT * FROM nakls WHERE status='pending' AND picker_id=? ORDER BY id", (st["id"],))
        if not rows:
            return await self.send(u["chat_id"], tr(lang, "pick_none"), reply_markup=self.menu(lang, "picker"))
        kb = {"inline_keyboard": [[{"text": f"{'📦' if r['kind'] == 'sale' else '📥'} № {r['no']} — {r['client_name']}"[:60],
                                    "callback_data": f"open:{r['id']}"}] for r in rows[:40]]}
        await self.send(u["chat_id"], tr(lang, "pick_list", n=len(rows)), reply_markup=kb)

    # ---------- o'tkazilgandan keyin ----------
    async def notify_manager(self, n, key, **kw):
        link = db.q1("SELECT * FROM tg_users WHERE staff_id=?", (n.get("manager_id"),)) if n.get("manager_id") else None
        if not link or self.status != "ok":
            return
        lang = link.get("lang") or "uz"
        txt = tr(lang, key, no=escape(str(n["no"])), client=escape(n.get("client_name") or ""), picker=escape(n.get("picker") or "—"),
                 dt=now_s(), usd=money(n.get("total") or 0), **kw)
        if key in ("mgr_shipped", "mgr_received"):
            bought = db.q("SELECT client_name,total FROM nakls WHERE parent_id=? ORDER BY id", (n["id"],))
            if bought:
                txt += "\n\n" + tr(lang, "mgr_bought") + "".join(f"\n• {escape(b['client_name'])} — {money(b['total'])} $" for b in bought)
        try:
            await self.send(link["chat_id"], txt, reply_markup=self.menu(lang, "manager"))
        except TgError:
            pass

    async def after_post(self, nid: int):
        """genfin'ga o'tgach: mijozga PDF, komplektovshik xabarini yopish, menejerga xabar."""
        n = db.q1("SELECT * FROM nakls WHERE id=?", (nid,))
        if not n:
            return
        try:
            sale = n["kind"] == "sale"
            await self.close_pick(n, "st_shipped" if sale else "st_received", dt=now_s())
            if sale:
                await self.send_nakl(nid)
            await self.notify_manager(n, "mgr_shipped" if sale else "mgr_received")
        except Exception:
            log.exception("after_post failed")

    # ---------- menejer hisobotlari ----------
    @staticmethod
    def mgr_where(st):
        return "(manager_id=? OR (manager_id IS NULL AND manager=?))", (st["id"], st["name"])

    async def show_sales(self, u, st, period):
        lang = u.get("lang") or "uz"
        today = date.today()
        if period == "today":
            d1 = d2 = today
        elif period == "prev":
            d2 = today.replace(day=1) - timedelta(days=1)
            d1 = d2.replace(day=1)
        else:
            period, d1, d2 = "month", today.replace(day=1), today
        w, args = self.mgr_where(st)
        rows = db.q(f"SELECT * FROM nakls WHERE kind='sale' AND COALESCE(status,'done')='done' AND parent_id IS NULL AND {w} "
                    "AND date>=? AND date<=? ORDER BY date, id", (*args, d1.isoformat(), d2.isoformat()))
        if not rows:
            return await self.send(u["chat_id"], tr(lang, "sales_none"), reply_markup=self.menu(lang, "manager"))
        rate = await core.get_rate()
        tot = sum(r["total"] or 0 for r in rows)
        blocks = [tr(lang, "sales_head", period=tr(lang, "s_" + period))]
        blocks += [f"• {fdate(r['date'])[:5]} № {escape(str(r['no']))} — {escape(r['client_name'] or '')} — {money(r['total'] or 0)} $" for r in rows]
        blocks.append("\n" + tr(lang, "sales_total", n=len(rows), usd=money(tot), uzs=uzs(tot, rate)) + "\n" + tr(lang, "rate_note", rate=money(rate, 0)))
        await self.send_long(u["chat_id"], blocks, lang, "manager")

    async def show_client_debts(self, u, st):
        lang = u.get("lang") or "uz"
        w, args = self.mgr_where(st)
        ids = {r["client_id"] for r in db.q(f"SELECT DISTINCT client_id FROM nakls WHERE kind='sale' AND COALESCE(status,'done')='done' "
                                            f"AND parent_id IS NULL AND {w}", args)}
        try:
            rate = await core.get_rate()
            cur = db.get_settings().get("debt_currency", "USD")
            d = await core.gf().debts(True)
            names = {c["id"]: c.get("name", "") for c in await core.gf().counterparties()}
        except Exception:
            return await self.send(u["chat_id"], tr(lang, "error"))
        bal = {}
        for r in d.get("receivables", []):
            if r.get("counterparty_id") in ids:
                bal[r["counterparty_id"]] = bal.get(r["counterparty_id"], 0) + core.fnum(r.get("amount"))
        for r in d.get("payables", []):
            if r.get("counterparty_id") in ids:
                bal[r["counterparty_id"]] = bal.get(r["counterparty_id"], 0) - core.fnum(r.get("amount"))
        bal = {k: round(core.to_usd(v, cur, rate), 2) for k, v in bal.items()}
        bal = {k: v for k, v in bal.items() if abs(v) > 0.005}
        if not bal:
            return await self.send(u["chat_id"], tr(lang, "cdebt_none"), reply_markup=self.menu(lang, "manager"))
        blocks = [tr(lang, "cdebt_head")]
        for k, v in sorted(bal.items(), key=lambda x: -x[1]):
            blocks.append(f"• {escape(names.get(k, str(k)))} — <b>{money(v)} $</b>" if v > 0 else
                          f"• {escape(names.get(k, str(k)))} — {money(-v)} $ ({tr(lang, 'cdebt_adv')})")
        pos = sum(v for v in bal.values() if v > 0)
        blocks.append("\n" + tr(lang, "cdebt_total", usd=money(pos), uzs=uzs(pos, rate)) + "\n" + tr(lang, "rate_note", rate=money(rate, 0))
                      + f"\n\n<i>{tr(lang, 'as_of', dt=now_s())}</i>")
        await self.send_long(u["chat_id"], blocks, lang, "manager")

    async def show_pending(self, u, st):
        lang = u.get("lang") or "uz"
        w, args = self.mgr_where(st)
        rows = db.q(f"SELECT * FROM nakls WHERE status='pending' AND {w} ORDER BY id", args)
        if not rows:
            return await self.send(u["chat_id"], tr(lang, "pending_none"), reply_markup=self.menu(lang, "manager"))
        blocks = [tr(lang, "pending_head")]
        for r in rows:
            line = (f"\n<b>№ {escape(str(r['no']))}</b> — {escape(r['client_name'] or '')}, {money(r['total'] or 0)} $\n"
                    f"   {tr(lang, 'k_' + r['kind'])} · {tr(lang, 'picker')}: {escape(r['picker'] or '—')} · {fdate((r['created_at'] or '')[:10])} {(r['created_at'] or '')[11:16]}")
            if r.get("post_error"):
                line += f"\n   ❌ {escape(r['post_error'][:150])}"
            blocks.append(line)
        await self.send_long(u["chat_id"], blocks, lang, "manager")


def unlink(tg_user_id: int):
    db.ex("UPDATE tg_users SET counterparty_id=NULL, cp_name=NULL, phone=NULL, linked_at=NULL, staff_id=NULL, role=NULL "
          "WHERE tg_user_id=?", (tg_user_id,))


async def notify_unlinked(link):
    """Uzilgan foydalanuvchiga xabar (bot ishlamasa — jim)."""
    if bot.status != "ok" or not link:
        return
    try:
        await bot.send(link["chat_id"], tr(link.get("lang"), "unlinked"), reply_markup={"remove_keyboard": True})
    except Exception:
        pass


bot = Bot()
