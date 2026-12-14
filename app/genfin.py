"""genfin API bilan ishlash: o'qish, yozish, kesh va so'rovlar chegarasi (120/min)."""
import asyncio
import time
from datetime import date

import httpx

from . import demo


class GenfinError(Exception):
    def __init__(self, status, detail):
        super().__init__(f"genfin {status}: {detail}")
        self.status = status
        self.detail = detail


class Genfin:
    def __init__(self, base_url: str, api_key: str):
        self.base_url = (base_url or "https://genfin.upgrow.uz/api").rstrip("/")
        self.api_key = api_key or ""
        self.demo = not self.api_key
        self._calls = []  # so'rovlar vaqti (oxirgi 60 soniya)
        self._lock = asyncio.Lock()
        self._cache = {}
        self._client = httpx.AsyncClient(timeout=30)

    # ---------- past darajadagi so'rov ----------
    async def _throttle(self):
        async with self._lock:
            now = time.monotonic()
            self._calls = [t for t in self._calls if now - t < 60]
            if len(self._calls) >= 110:
                await asyncio.sleep(60 - (now - self._calls[0]) + 0.1)
            self._calls.append(time.monotonic())

    async def request(self, method, path, params=None, json=None):
        if self.demo:
            return demo.handle(method, path, params or {}, json)
        await self._throttle()
        url = f"{self.base_url}/{path.lstrip('/')}"
        headers = {"Authorization": f"Api-Key {self.api_key}"}
        for attempt in range(3):
            r = await self._client.request(method, url, params=params, json=json, headers=headers)
            if r.status_code == 429 and attempt < 2:
                await asyncio.sleep(20)
                continue
            if r.status_code >= 500 and attempt < 2:
                await asyncio.sleep(2)
                continue
            break
        if r.status_code == 204:
            return None
        try:
            data = r.json()
        except ValueError:
            data = r.text
        if r.status_code >= 400:
            raise GenfinError(r.status_code, data)
        return data

    async def list_all(self, path, params=None, limit_pages=200):
        params = dict(params or {})
        params["page_size"] = 100
        page, out = 1, []
        while page <= limit_pages:
            params["page"] = page
            data = await self.request("GET", path, params=params)
            if isinstance(data, list):
                return data
            out.extend(data.get("results", []))
            if not data.get("next"):
                break
            page += 1
        return out

    async def cached(self, key, ttl, factory, force=False):
        hit = self._cache.get(key)
        if hit and not force and time.monotonic() - hit[0] < ttl:
            return hit[1]
        val = await factory()
        self._cache[key] = (time.monotonic(), val)
        return val

    def invalidate(self, *keys):
        for k in keys:
            self._cache.pop(k, None)

    # ---------- resurslar ----------
    async def counterparties(self, force=False):
        return await self.cached("cp", 300, lambda: self.list_all("/counterparties/", {"is_active": "true"}), force)

    async def inventory(self, force=False):
        return await self.cached("inv", 120, lambda: self.list_all("/accounting/inventory/", {"item_type": "product"}), force)

    async def directions(self):
        return await self.cached("dir", 600, lambda: self.list_all("/directions/"))

    async def debts(self, force=False):
        return await self.cached("debts", 60, lambda: self.request("GET", "/reports/debts/"), force)

    async def counterparty_balance(self, cp_id):
        return await self.request("GET", f"/counterparties/{cp_id}/balance/")

    async def usd_rate(self):
        async def f():
            data = await self.request("GET", "/operations/exchange-rates/")
            for r in data or []:
                if r.get("currency") == "USD":
                    return float(r.get("rate") or 0)
            return 0.0
        return await self.cached("rate", 1800, f)

    async def obligations(self, counterparty=None, direction=None, date_from=None, max_pages=20):
        """Majburiyatlar, yangilari birinchi. date_from berilsa, undan eskilari kelganda to'xtaydi."""
        params = {"ordering": "-date", "page_size": 100}
        if counterparty:
            params["counterparty"] = counterparty
        if direction:
            params["direction"] = direction
        out, page = [], 1
        while page <= max_pages:
            params["page"] = page
            data = await self.request("GET", "/obligations/", params=params)
            rows = data.get("results", []) if isinstance(data, dict) else (data or [])
            stop = False
            for o in rows:
                if date_from and str(o.get("date", "")) < date_from:
                    stop = True
                    break
                out.append(o)
            if stop or not (isinstance(data, dict) and data.get("next")):
                break
            page += 1
        return out

    async def create_obligation(self, payload):
        res = await self.request("POST", "/obligations/", json=payload)
        self.invalidate("inv", "debts")
        return res

    async def update_counterparty(self, cp_id, data):
        res = await self.request("PATCH", f"/counterparties/{cp_id}/", json=data)
        self.invalidate("cp")
        return res

    async def check(self):
        """Ulanishni tekshirish: kalit ishlaydimi, yozish huquqi bormi (faqat o'qib bilamiz)."""
        info = {"demo": self.demo, "ok": False}
        try:
            d = await self.request("GET", "/directions/", params={"page_size": 100})
            info["ok"] = True
            info["directions"] = [{"id": x["id"], "name": x["name"]} for x in (d.get("results", []) if isinstance(d, dict) else d)]
        except GenfinError as e:
            info["error"] = f"{e.status}: {e.detail}"
        except httpx.HTTPError as e:
            info["error"] = str(e)
        return info


def today():
    return date.today().isoformat()
