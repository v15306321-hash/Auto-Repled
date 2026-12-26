"""Offline integration checks: python -m unittest test_mini."""
import asyncio
import hashlib
import hmac
import json
import os
import time
from unittest.mock import AsyncMock, patch
from urllib.parse import urlencode

from aiohttp import web
from aiohttp.test_utils import AioHTTPTestCase

from aiogram.types import (BotCommand, MenuButtonCommands, MenuButtonDefault, MenuButtonWebApp,
                           User, WebAppInfo, WebhookInfo)

import mini
import pricing
from decimal import Decimal
from datetime import datetime, timezone, timedelta
import bot_texts as tx

TOKEN = "12345:dummy"
OWNER = 123


def signed(uid, age=0):
    fields = dict(auth_date=str(int(time.time()) - age),
                  user=json.dumps(dict(id=uid, first_name="Test")))
    key = hmac.digest(b"WebAppData", TOKEN.encode(), "sha256")
    body = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    fields["hash"] = hmac.new(key, body.encode(), hashlib.sha256).hexdigest()
    return {"X-Telegram-Init-Data": urlencode(fields)}


class TestMini(AioHTTPTestCase):
    async def get_application(self):
        app = web.Application()
        self.search = mini.Search(AsyncMock(), OWNER)
        self.order = AsyncMock(return_value="ok")
        self.languages = {}
        rates = patch.dict(pricing.RATES, UZS=Decimal("12057"))
        rates.start()
        self.addCleanup(rates.stop)
        self.open_screen = AsyncMock()
        mini.register(app, self.search, TOKEN, self.order,
                      lambda days: {"orders": ["private"], "days": days}, lambda: {}, self.open_screen, self.languages.get)
        return app

    async def post(self, uid, action, **data):
        return await self.client.post("/mini/api", headers=signed(uid), json=dict(action=action, **data))

    async def test_private_operations(self):
        with patch("operations.request",return_value={"ok":True}) as request:
            for action in ("report","ledger","cash","delete","clients","status","quota"):
                self.assertEqual((await self.post(42,"operations",op=action)).status,403)
            request.assert_not_called()
            self.assertEqual((await self.post(OWNER,"operations",op="report")).status,200)

    async def test_chat_menu(self):
        bot = AsyncMock()
        base = "https://example.org"
        menu = MenuButtonWebApp(text="Mini App", web_app=WebAppInfo(url=base + "/mini"))
        bot.get_me.return_value = User(id=100, is_bot=True, first_name="Test", username="example_bot")
        bot.get_webhook_info.return_value = WebhookInfo(
            url=base + "/webhook", has_custom_certificate=False, pending_update_count=0)
        bot.get_my_commands.return_value = [BotCommand(command="mini", description="Mini App")]
        bot.get_chat_menu_button.side_effect = [MenuButtonCommands(), menu, MenuButtonDefault()]
        with self.assertLogs(level="INFO") as logs:
            await mini.setup_telegram(bot, base + "/", OWNER)
        bot.set_chat_menu_button.assert_awaited_once_with(chat_id=None, menu_button=menu)
        self.assertIn("menu=True webhook=True pending=0 /mini=True", logs.output[0])
        self.assertIn("owner menu=True /mini=True", logs.output[1])
        bot.set_chat_menu_button.reset_mock()
        bot.get_chat_menu_button.side_effect = [menu, MenuButtonDefault()]
        await mini.setup_telegram(bot, base, OWNER)
        bot.set_chat_menu_button.assert_not_awaited()
        bot.get_chat_menu_button.side_effect = [menu, MenuButtonCommands(), menu]
        await mini.setup_telegram(bot, base, OWNER)
        bot.set_chat_menu_button.assert_awaited_once_with(chat_id=OWNER, menu_button=menu)

        bot.set_chat_menu_button.reset_mock()
        bot.get_chat_menu_button.side_effect = [MenuButtonCommands(), MenuButtonCommands(), menu]
        with patch("mini.asyncio.sleep", new_callable=AsyncMock) as delay:
            with self.assertLogs(level="INFO") as logs:
                await mini.setup_telegram(bot, base, None)
            delay.assert_awaited_once_with(1)
        self.assertIn("menu=True", logs.output[0])
        bot.set_chat_menu_button.assert_awaited_once_with(chat_id=None, menu_button=menu)

    async def test_access(self):
        self.assertEqual((await self.client.get("/mini")).status, 200)
        for headers in ({}, signed(OWNER, 4000), {"X-Telegram-Init-Data": "invalid"}):
            response = await self.client.post("/mini/api", headers=headers, json=dict(action="init"))
            self.assertEqual(response.status, 401)
        client = await (await self.post(42, "init")).json()
        self.assertFalse(client["admin"])
        self.assertNotIn("state", client)
        self.assertNotIn("panel", client)
        for action in ("status", "cancel", "search", "manage", "dashboard", "mailing"):
            self.assertEqual((await self.post(42, action)).status, 403)
        owner = await (await self.post(OWNER, "init")).json()
        self.assertIn("tashkent", owner["cities"])
        self.assertIn("food", owner["niches"])

    async def test_mailing_access(self):
        with patch("mailing_panel.report",new=AsyncMock(return_value={"greetings":4})) as read:
            self.assertEqual((await self.post(42,"mailing",days="7")).status,403)
            self.assertEqual((await self.post(OWNER,"mailing",days="3")).status,400)
            read.assert_not_awaited()
            self.assertEqual(await (await self.post(OWNER,"mailing",days="7")).json(),{"greetings":4})
            read.assert_awaited_once_with(7)

    async def test_two_services(self):
        visitor = await (await self.post(42, "init", view="admin")).json()
        self.assertFalse(visitor["admin"])
        self.assertNotIn("cities", visitor)
        self.assertNotIn("panel", visitor)
        self.assertNotIn("adminView", visitor)
        self.assertNotIn('id="find"', await (await self.client.get("/mini")).text())
        self.assertIn("items", visitor)
        owner = await (await self.post(OWNER, "init")).json()
        self.assertNotIn("items", owner)
        self.assertIn('id="find"', owner["adminView"])
        self.assertEqual(owner["panel"]["orders"], ["private"])
        preview = await (await self.post(OWNER, "init", view="shop")).json()
        self.assertTrue(preview["preview"])
        self.assertNotIn("panel", preview)
        self.assertEqual((await self.post(OWNER, "brief")).status, 403)
        self.assertEqual((await self.post(42, "manage", screen="orders")).status, 403)
        self.open_screen.assert_not_awaited()
        await self.post(OWNER, "manage", screen="orders")
        self.open_screen.assert_awaited_once_with(OWNER, "orders")
        await self.post(42, "payment", screen="orders")
        self.open_screen.assert_awaited_with(42, "payment")
        await self.post(42, "brief")
        self.order.assert_awaited_once()

    async def test_catalog(self):
        bad = await self.post(42, "order", item="ai", plan="once")
        self.assertEqual(bad.status, 400)
        self.order.assert_not_awaited()
        for invalid in ("regular", "saving", "deals", "category", "name", "annual"):
            self.assertEqual((await self.post(42, "order", item="ai", plan=invalid)).status, 400)
        response = await self.post(42, "order", item="landing", plan="once", quote="от $130", price="free")
        self.assertEqual(response.status, 200)
        self.assertEqual(self.order.await_args.args[1], "Лендинг · Разовая покупка · от $130")

    async def test_russian_usd(self):
        self.languages[42] = "ru"
        data = await (await self.post(42, "init")).json()
        self.assertEqual(data["currency"], "USD")
        self.assertNotIn("₽", json.dumps(data, ensure_ascii=False))
        self.assertIn("$80", data["items"]["shop"]["desc"])
        landing = data["items"]["landing"]
        self.assertEqual(landing["monthly"], "от $14")
        self.assertEqual(landing["quarterly"], "от $37,80")
        self.assertEqual(landing["semiannual"], "от $71,40")
        stale = await self.post(42, "order", item="landing", plan="once", quote="от 10 810 ₽")
        self.assertEqual(stale.status, 409)
        self.order.assert_not_awaited()

    async def test_rate_change_before_submission(self):
        self.languages[42] = "uz"
        data = await (await self.post(42, "init")).json()
        quote = data["items"]["landing"]["semiannual"]
        with patch.dict(pricing.RATES, UZS=Decimal("13000")):
            for fields in ({}, {"quote": "0"}, {"quote": quote}):
                response = await self.post(42, "order", item="landing", plan="semiannual", **fields)
                self.assertEqual(response.status, 409)
            self.order.assert_not_awaited()
            new = (await (await self.post(42, "init")).json())["items"]["landing"]["semiannual"]
            response = await self.post(42, "order", item="landing", plan="semiannual", quote=new)
            self.assertEqual(response.status, 200)
            self.assertIn(new, self.order.await_args.args[1])

    async def test_local_totals(self):
        def number(value):
            return Decimal("".join(c for c in value if c.isdigit() or c == ",").replace(",", "."))

        for lang, symbol in zip(tx.LANGS, ("$", "so‘m", "₸", "сом", "֏", "₾", "MDL")):
            self.languages[42] = lang
            data = await (await self.post(42, "init")).json()
            if lang != "ru":
                self.assertNotIn("$", json.dumps(data, ensure_ascii=False))
            for key, item in data["items"].items():
                self.assertEqual(item["once"] is None, key == "ai")
                if item["once"]:
                    self.assertIn(symbol, item["once"])
                if key in ("shop", "paybot"):
                    self.assertIn(symbol, item["desc"])
                self.assertIn(symbol, item["monthly"])
                for plan, months, pct in (("quarterly", 3, 10), ("semiannual", 6, 15)):
                    self.assertIn(symbol, item[plan])
                    deal = item["deals"][plan]
                    regular = number(item["monthly"]) * months
                    self.assertEqual(deal["percent"], pct)
                    self.assertEqual(number(deal["regular"]), regular)
                    self.assertEqual(number(deal["saving"]), regular * pct / 100)
                    self.assertEqual(number(item[plan]), regular * (100 - pct) / 100)
                    response = await self.post(42, "order", locale=lang, item=key, plan=plan, quote=item[plan])
                    self.assertEqual(response.status, 200)
                    self.assertEqual(self.order.await_args.args[1],
                                     f"{item['name']} · {tx.T[lang]['app'][plan]} (−{pct}%) · {item[plan]}")

    def test_bank_rates(self):
        today = datetime.now(timezone(timedelta(hours=5))).strftime("%d.%m.%Y")
        rows = [dict(Ccy=k, Rate=v, Nominal="1", Date=today) for k, v in pricing.SNAPSHOT.items()]
        rows[0]["Rate"] = "12000"
        kzt = next(row for row in rows if row["Ccy"] == "KZT")
        kzt.update(Rate="250", Nominal="10")
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(pricing.parse_cbu(rows)["KZT"], Decimal("480"))
            self.assertEqual(pricing.parse_cbu(rows)["UZS"], Decimal("12000"))
            with self.assertRaises(ValueError):
                pricing.parse_cbu(rows[:-1])
            with patch.dict(os.environ, USD_TO_KZT="490.5", USD_TO_USD="99"):
                self.assertEqual(pricing.parse_cbu(rows)["KZT"], Decimal("490.5"))
                self.assertEqual(pricing.parse_cbu(rows)["USD"], Decimal("1"))
            kzt["Rate"] = "0"
            with self.assertRaises(ValueError):
                pricing.parse_cbu(rows)

    async def test_saved_language(self):
        for lang, t in tx.T.items():
            self.languages[42] = lang
            data = await (await self.post(42, "init", lang="other", locale="other")).json()
            self.assertEqual(data["lang"], lang)
            self.assertEqual(set(data["ui"]), set(mini.shop_text("ru")))
            self.assertEqual(data["ui"]["semiannual"], t["app"]["semiannual"])
            for key, item in data["items"].items():
                self.assertEqual(item["name"], t["names"][key])
                self.assertEqual(item["desc"], t["desc"][key].format(extra=pricing.money(pricing.local_amount(80, lang), lang)))
            if lang in ("ru", "uz"):
                price = {"ru": "$71,40", "uz": "867 000 so‘m"}[lang]
                self.assertEqual(data["items"]["landing"]["semiannual"], t["from"].format(p=price))
            response = await self.post(42, "order", locale=lang, item="ai", plan="semiannual",
                                       quote=data["items"]["ai"]["semiannual"])
            self.assertEqual(response.status, 200)
            self.assertIn(t["app"]["semiannual"], self.order.await_args.args[1])
            result = await (await self.post(42, "payment", locale=lang)).json()
            self.assertEqual(result["message"], t["app"]["chat"])
        self.order.reset_mock()
        self.languages[42] = "uz"
        response = await self.post(42, "order", locale="ru", item="ai", plan="semiannual")
        self.assertEqual(response.status, 409)
        self.order.assert_not_awaited()
        self.assertEqual((await (await self.post(43, "init")).json())["lang"], "ru")

    async def test_priority_access(self):
        with patch.dict(os.environ,LF_MODE="live"),patch("leadfinder.priority.request",return_value={"day":"2026-12-23"}) as select:
            args=dict(city="almaty",niche="food",limit="17",day="2026-12-23")
            self.assertEqual((await self.post(42,"search",**args)).status,403)
            self.assertEqual((await self.post(OWNER,"search")).status,400)
            select.assert_not_called()
            self.assertEqual((await self.post(OWNER,"search",**args)).status,200)
            select.assert_called_once_with("search",city="almaty",niche="food",limit="17",date="2026-12-23")
            self.assertIsNone(self.search.task)

    async def test_commands(self):
        with patch.dict(os.environ, {k: "mock" for k in mini.SECRETS}):
            self.assertIn("/search", await self.search.command("search", None))
            self.assertEqual((await self.post(OWNER, "search", city="bad", niche="food", limit="5")).status, 400)
            async def wait(*args):
                await asyncio.Event().wait()
            self.search.worker = wait
            await self.search.command("search", "tashkent food 5")
            self.assertIn("Ташкент", await self.search.command("status", None))
            self.assertEqual((await self.post(OWNER, "search", city="tashkent", niche="food", limit="5")).status, 400)
            await self.search.command("cancel", None)
            self.assertEqual(self.search.state["phase"], "stopped")

    async def test_delivery(self):
        async def worker(city, niche, limit, directory):
            (directory / "result.json").write_text('{"checked":1,"leads":[{"title":"Example"}]}')
            (directory / "leads.csv").write_bytes(b"csv")
            return 0
        self.search.worker = worker
        with patch.dict(os.environ, {k: "mock" for k in mini.SECRETS}):
            response = await self.post(OWNER, "search", city="tashkent", niche="food", limit="5")
            self.assertEqual(response.status, 200)
            await self.search.task
            self.assertEqual(self.search.bot.send_document.await_args.args[0], OWNER)
            self.assertEqual(self.search.state["phase"], "done")

    async def test_pipeline_read_only(self):
        import sys
        import tempfile
        from datetime import datetime, timezone
        from pathlib import Path
        from types import SimpleNamespace as NS

        with patch.object(sys, "path", [str(mini.ROOT / "leadfinder"), *sys.path]):
            import mini_search as worker

        channel = NS(id=1, broadcast=True, access_hash=2, username="cafe_test", title="Кафе Ташкент")
        results = NS(chats=[channel], full_chat=NS(about="Меню и доставка", participants_count=75))
        posts = [NS(id=i, date=datetime.now(timezone.utc), message="Заказ, меню, бронь") for i in range(6)]
        with (tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, LF_SESSION=""),
              patch.object(worker, "connect", return_value=AsyncMock()),
              patch.object(worker.finder, "tg_call", AsyncMock(return_value=results)) as call,
              patch.object(worker.finder, "read_messages", AsyncMock(return_value=posts)),
              patch.object(worker.finder, "sleep", AsyncMock())):
            await worker.search("tashkent", "food", 5, Path(tmp))
            result = json.loads((Path(tmp) / "result.json").read_text())
            self.assertEqual(result["leads"][0]["handle"], "@cafe_test")
            self.assertIn(b"@cafe_test", (Path(tmp) / "leads.csv").read_bytes())
            self.assertEqual([type(c.args[1]).__name__ for c in call.await_args_list],
                             ["SearchRequest"] * 5 + ["GetFullChannelRequest"])
