#!/usr/bin/env bash
# Обновление ombor на сервере: bash /opt/ombor/deploy/update.sh
set -euo pipefail
cd /opt/ombor
git pull --ff-only
/opt/ombor/venv/bin/pip install -q -r requirements.txt
systemctl restart ombor
sleep 2
systemctl is-active ombor
