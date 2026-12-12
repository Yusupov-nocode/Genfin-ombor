#!/usr/bin/env bash
# Ombor veb-ilovasini Debian/Ubuntu serverga o'rnatish yoki yangilash.
# Ishlatish:  bash install.sh ombor.sizning-domen.uz
set -euo pipefail

DOMAIN="${1:-}"
REPO="${OMBOR_REPO:-https://github.com/Yusupov-nocode/Genfin-ombor.git}"
BRANCH="${OMBOR_BRANCH:-main}"
APP=/opt/ombor
ENVF=/etc/ombor.env

if [ "$(id -u)" != "0" ]; then echo "root sifatida ishga tushiring (sudo)"; exit 1; fi
if [ -z "$DOMAIN" ]; then echo "Domen kiriting:  bash install.sh ombor.domen.uz"; exit 1; fi

echo "== 1/6 Paketlar"
apt-get update -y
apt-get install -y python3 python3-venv git curl ca-certificates gnupg
if ! apt-get install -y caddy; then
  curl -1sLf https://dl.cloudsmith.io/public/caddy/stable/gpg.key | gpg --dearmor --yes -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
  curl -1sLf https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt > /etc/apt/sources.list.d/caddy-stable.list
  apt-get update -y && apt-get install -y caddy
fi

echo "== 2/6 Dastur kodi"
id ombor >/dev/null 2>&1 || useradd --system --home "$APP" --shell /usr/sbin/nologin ombor
git config --global --add safe.directory "$APP" 2>/dev/null || true
if [ -d "$APP/.git" ]; then
  git -C "$APP" fetch --depth 1 origin "$BRANCH" && git -C "$APP" reset --hard "origin/$BRANCH"
else
  rm -rf "$APP.tmp" && git clone --depth 1 -b "$BRANCH" "$REPO" "$APP.tmp"
  mkdir -p "$APP" && cp -a "$APP.tmp/." "$APP/" && rm -rf "$APP.tmp"
fi

echo "== 3/6 Python muhiti"
python3 -m venv "$APP/venv"
"$APP/venv/bin/pip" install -q --upgrade pip
"$APP/venv/bin/pip" install -q -r "$APP/requirements.txt"
mkdir -p "$APP/data"
chown -R ombor:ombor "$APP"

echo "== 4/6 Sozlamalar fayli"
NEWPASS=""
if [ ! -f "$ENVF" ]; then
  NEWPASS="$(python3 -c 'import secrets,string; a=string.ascii_letters+string.digits; print("".join(secrets.choice(a) for _ in range(14)))')"
  cat > "$ENVF" <<EOT
OMBOR_DB=$APP/data/ombor.db
ADMIN_USER=admin
ADMIN_PASSWORD=$NEWPASS
# genfin API kalitini shu yerga yozish mumkin yoki dasturning Настройки bo'limida kiriting:
GENFIN_API_KEY=
EOT
  chmod 600 "$ENVF"
fi

echo "== 5/6 Xizmat (systemd)"
cat > /etc/systemd/system/ombor.service <<EOT
[Unit]
Description=Ombor veb-ilovasi (genfin)
After=network-online.target

[Service]
User=ombor
WorkingDirectory=$APP
EnvironmentFile=$ENVF
Environment=TZ=Asia/Tashkent
ExecStart=$APP/venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 --proxy-headers
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOT
systemctl daemon-reload
systemctl enable ombor >/dev/null
systemctl restart ombor

echo "== 6/6 HTTPS (Caddy) — $DOMAIN"
cat > /etc/caddy/Caddyfile <<EOT
$DOMAIN {
	encode gzip
	reverse_proxy 127.0.0.1:8000
}
EOT
if command -v ufw >/dev/null && ufw status | grep -q active; then ufw allow 80/tcp; ufw allow 443/tcp; fi
systemctl enable caddy >/dev/null
systemctl restart caddy

sleep 2
if curl -fs http://127.0.0.1:8000/healthz >/dev/null; then echo "Dastur ishlayapti."; else echo "DIQQAT: dastur javob bermadi. Tekshirish: journalctl -u ombor -n 50"; fi
echo
echo "Manzil:  https://$DOMAIN"
if [ -n "$NEWPASS" ]; then
  echo "Kirish:  login = admin   parol = $NEWPASS"
  echo "(Parolni yozib oling va kirgandan keyin Настройки → Мой пароль bo'limida almashtiring.)"
else
  echo "Kirish ma'lumotlari avvalgidek (birinchi o'rnatishda berilgan)."
fi
