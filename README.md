# Ombor — склад и накладные (genfin)

Veb-ilova Business Explorer o'rniga. Ma'lumotlarni genfin'dan o'qiydi va nakladnoylarni genfin'ga
«Обязательства» sifatida yozadi: sotuv — «Мы передали» (we_gave), kirim — «Нам передали» (they_gave).
Interfeys rus tilida.

## Ish tartibi

1. Menejer nakladnoyni to'ldiradi, komplektovshikni tanlaydi va «ОК — на сборку» bosadi.
   Nakladnoy «Ожидают отправки» bo'limiga tushadi, genfin'ga hali yozilmaydi, tovar band qilinadi.
2. Omborda yetmagan tovar uchun «У кого берём» (genfin'dagi yetkazib beruvchilar) va kirim narxi ko'rsatiladi —
   miqdor faqat yetmagan qism, narx sukut bo'yicha oxirgi tannarx.
3. Komplektovshikka Telegram-botda PDF keladi. U yukni yig'ib «Груз отправлен» (kirimda «Товар принят») bosadi.
4. Shunda genfin'ga avval yetkazib beruvchilardan kirimlar, keyin sotuv yoziladi; mijozga PDF, menejerga xabar boradi.
5. Komplektovshik botga ulanmagan bo'lsa, administrator «Ожидают отправки» bo'limida «Провести вручную» qiladi.

## Telegram-bot

Token @BotFather'dan olinadi va **Настройки → Telegram-бот** maydoniga kiritiladi (chatga yozilmaydi).
Har kim botda tilni tanlab, o'z telefon raqamini yuboradi; raqam qidiriladi:

- **xodimlar** (Настройки → Справочники, menejer/komplektovshik telefoni) — komplektovshik nakladnoylarni yig'adi,
  menejer o'z sotuvlarini, mijozlari qarzini va jo'natilmagan nakladnoylarni ko'radi;
- **kontragentlar** (genfin'dagi telefon) — mijoz nakladnoylarni PDF holatida oladi, qarzini va xaridlarini ko'radi.

Bitta raqam faqat bitta odamga tegishli. Raqam o'zgarsa, eski Telegram akkaunt uziladi.

## Зарплата

Faqat administrator ko'radi; faqat dasturda saqlanadi (genfin'ga yozilmaydi), summalar so'mda.
Xodimlar ro'yxati → FIO ustiga bosilsa karta: rasm, ma'lumotlar, oklad tarixi, tanlangan oy (KPI, jarima,
avans va to'lovlar), oylar bo'yicha jadval. Начислено = Оклад + KPI − Штраф; Остаток = Начислено − Аванс − Выплачено
(har oy alohida, keyingi oyga o'tmaydi).

## Serverga o'rnatish (Debian/Ubuntu)

1. Domen uchun **A-yozuv**: `ombor.domen.uz → server IP`.
2. Serverda root bo'lib:

```bash
curl -fsSL https://raw.githubusercontent.com/Yusupov-nocode/Genfin-ombor/main/deploy/install.sh -o install.sh
bash install.sh ombor.domen.uz
```

3. Skript oxirida manzil va admin paroli chiqadi.
4. **Настройки → Подключение к genfin**: API-kalit («Чтение и запись»), «Сохранить», «Проверить подключение».
5. **Настройки → Справочники**: menejerlar va komplektovshiklar (telefoni bilan); **Пользователи и права**: kirish loginlari.

API-kalit kiritilmaguncha dastur **DEMO-rejimda** ishlaydi (soxta ma'lumotlar, genfin'ga hech narsa yozilmaydi).

## Yangilash

```bash
bash /opt/ombor/deploy/update.sh
```

Ma'lumotlar (`/opt/ombor/data/ombor.db`) va sozlamalar (`/etc/ombor.env`) saqlanib qoladi.

## Foydali buyruqlar

```bash
systemctl status ombor          # holati
journalctl -u ombor -n 100      # xatolar jurnali
systemctl restart ombor         # qayta ishga tushirish
```

## Tuzilishi

- `app/main.py` — server (FastAPI): sahifalar va API
- `app/flow.py` — nakladnoy jarayoni: yaratish, band qilish, genfin'ga o'tkazish (kirim + sotuv)
- `app/tgbot.py` — Telegram-bot (mijozlar, menejerlar, komplektovshiklar)
- `app/core.py` — umumiy yordamchilar: genfin ulanishi, kurs, qoldiq, balans, telefonlar
- `app/salary.py` — ish haqi bo'limi
- `app/genfin.py` — genfin API, `app/demo.py` — demo-rejim, `app/db.py` — SQLite, `app/pdf.py` — nakladnoy PDF
- `static/` — interfeys (index.html, app.js, style.css, login.html, print.html)
- `deploy/install.sh` — o'rnatish (Python venv + systemd + Caddy HTTPS), `deploy/update.sh` — yangilash

Dasturning o'z bazasida: foydalanuvchilar, xodimlar, loyihalar, nakladnoylar jurnali (yig'ilayotganlari ham),
Telegram foydalanuvchilari, sozlamalar. Kontragentlar, tovarlar, qoldiqlar, tannarx, balans va xaridlar tarixi
genfin'dan olinadi.
