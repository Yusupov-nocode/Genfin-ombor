#!/usr/bin/env bash
# Kompyuterda (Mac/Linux) sinash uchun ishga tushirish.
set -e
cd "$(dirname "$0")"
[ -d venv ] || python3 -m venv venv
./venv/bin/pip install -q --upgrade pip
./venv/bin/pip install -q -r requirements.txt
echo
echo "Brauzerda oching:  http://localhost:8000"
echo "Birinchi ishga tushishda admin paroli quyida '*** Admin yaratildi' qatorida chiqadi."
echo "To'xtatish: Ctrl+C"
echo
exec ./venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
