# Ombor — склад и накладные (genfin)

Veb-ilova Business Explorer o'rniga. Ma'lumotlarni genfin'dan o'qiydi va nakladnoylarni genfin'ga
«Обязательства» sifatida yozadi: sotuv — «Мы передали» (we_gave), kirim — «Нам передали» (they_gave).

## Serverga o'rnatish (Debian/Ubuntu)

1. Domeningiz uchun **A-yozuv** qo'shing: `ombor.domen.uz → 162.35.52.63` (domen sotib olingan saytning DNS bo'limida).
2. Serverga root bo'lib kiring (SSH yoki InterServer'dagi **Setup VNC / View Desktop**) va bajaring:

```bash
curl -fsSL https://raw.githubusercontent.com/Yusupov-nocode/Genfin-ombor/main/deploy/install.sh -o install.sh
bash install.sh ombor.domen.uz
```

3. Skript oxirida manzil va admin paroli chiqadi. Brauzerda `https://ombor.domen.uz` ni oching.
4. **Настройки → Подключение к genfin** bo'limida API-kalitni kiriting («Чтение и запись»), «Сохранить», keyin «Проверить подключение».
5. Shu yerda menejerlar, komplektovchilar, hisobchi muhandislar, yetkazib beruvchilar va foydalanuvchilarni qo'shing.

API-kalit kiritilmaguncha dastur **DEMO-rejimda** ishlaydi (soxta ma'lumotlar, genfin'ga hech narsa yozilmaydi).

## Yangilash

```bash
bash /opt/ombor/deploy/install.sh ombor.domen.uz
```

Ma'lumotlar (`/opt/ombor/data/ombor.db`) va sozlamalar (`/etc/ombor.env`) saqlanib qoladi.

## Foydali buyruqlar

```bash
systemctl status ombor          # holati
journalctl -u ombor -n 100      # xatolar jurnali
systemctl restart ombor         # qayta ishga tushirish
```

## Tuzilishi

- `app/main.py` — server (FastAPI), `app/genfin.py` — genfin API, `app/db.py` — SQLite, `app/demo.py` — demo-rejim
- `static/` — interfeys (index.html, app.js, style.css, login.html, print.html)
- `deploy/install.sh` — o'rnatish skripti (Python venv + systemd + Caddy HTTPS)

Dasturning o'z bazasida saqlanadi: foydalanuvchilar, xodimlar, loyihalar, hisob-kitoblar (KPI), nakladnoylar jurnali (hisobotlar uchun), xarid so'rovlari.
Kontragentlar, tovarlar, qoldiqlar, tannarx, balans va xaridlar tarixi har safar genfin'dan olinadi.
