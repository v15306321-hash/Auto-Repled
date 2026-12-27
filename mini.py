"""Telegram Mini App and owner-only search commands for Avenue Digital."""
import asyncio
import json
import logging
import os
import sys
import tempfile
import time
from pathlib import Path

from aiohttp import web
from aiogram.types import (BotCommandScopeChat, BufferedInputFile, InlineKeyboardButton,
                           MenuButtonWebApp, WebAppInfo)
from aiogram.utils.web_app import safe_parse_webapp_init_data

import bot_texts as tx
import pricing
from leadfinder import config

ROOT = Path(__file__).resolve().parent
CITIES = {k: v["name"] for k, v in config.CITIES.items()}
NICHES = {k: config.NICHES[k]["label"] for k in config.DEFAULT_NICHES if k not in config.EXCLUDED_NICHES}
LIMITS = ("5", "15", "30")
HELP = ("Пример: /search tashkent food 5\n"
        "Укажите город, нишу и число запросов (5, 15, 30). Все варианты есть в /mini.\n"
        "/status — ход поиска · /cancel — остановить")
SECRETS = ("TG_API_ID", "TG_API_HASH", "LF_SESSION")


def button(url, label="Открыть Mini App", view=""):
    return InlineKeyboardButton(text=label, web_app=WebAppInfo(url=url.rstrip("/") + "/mini" + view))


async def setup_telegram(bot, base_url, admin):
    """Configure the private-chat entry point and verify Telegram's saved settings."""
    url = base_url.rstrip("/") + "/mini"
    menu = MenuButtonWebApp(text="Mini App", web_app=WebAppInfo(url=url))

    async def ensure_menu(chat_id=None):
        scope = "owner" if chat_id is not None else "global"
        current = await bot.get_chat_menu_button(chat_id=chat_id)
        if chat_id is not None and current.type == "default":
            return True  # This chat inherits the global button.

        def matches(button):
            return button.type == "web_app" and button.web_app is not None and button.web_app.url == url

        if matches(current):
            return True
        accepted = await bot.set_chat_menu_button(chat_id=chat_id, menu_button=menu)
        # Telegram can return the old menu immediately after accepting a change.
        for delay in (0, 1, 3):
            if delay:
                await asyncio.sleep(delay)
            current = await bot.get_chat_menu_button(chat_id=chat_id)
            if matches(current):
                return True
        logging.warning("MiniApp %s accepted=%s returned=%s url_matches=%s", scope, accepted,
                        current.type, getattr(current.web_app, "url", None) == url)
        return False

    menu_ok = await ensure_menu()
    profile = await bot.get_me()
    webhook = await bot.get_webhook_info()
    commands = {cmd.command for cmd in await bot.get_my_commands()}
    logging.info("MiniApp @%s menu=%s webhook=%s pending=%d /mini=%s main_app=%s",
                 profile.username, menu_ok, webhook.url == base_url.rstrip("/") + "/webhook",
                 webhook.pending_update_count, "mini" in commands, bool(profile.has_main_web_app))
    if admin:
        owner_menu = await ensure_menu(admin)
        owner_commands = await bot.get_my_commands(scope=BotCommandScopeChat(chat_id=admin))
        logging.info("MiniApp owner menu=%s /mini=%s", menu_ok and owner_menu,
                     any(cmd.command == "mini" for cmd in owner_commands))


TERMS = pricing.TERMS
PLANS = ("monthly", *TERMS, "once")


def shop_text(lang):
    t = tx.T[lang]
    ui = dict(t["app"])
    for key, source in (("sites", "cat_sites"), ("bots", "cat_bots"), ("contact", "btn_contact"),
                        ("order", "btn_order"), ("subscription", "cat_sub")):
        ui[key] = t[source].split(" ", 1)[1]
    ui.update(perMonth=t["per_month"], once=t["once"])
    return ui


def plan_name(lang, plan):
    ui = tx.T[lang]["app"]
    if plan in TERMS:
        return f"{ui[plan]} (−{TERMS[plan][1]}%)"
    return ui["oneTime"] if plan == "once" else shop_text(lang)["subscription"]


class Search:
    def __init__(self, bot, admin):
        self.bot, self.admin = bot, admin
        self.task = None
        self.state = dict(phase="idle", message="")

    def start(self, city, niche, limit):
        if self.task and not self.task.done():
            raise ValueError("Поиск уже идёт. Посмотрите /status.")
        if city not in CITIES or niche not in NICHES or limit not in LIMITS:
            raise ValueError(HELP)
        if not self.admin or not all(os.getenv(k) for k in SECRETS):
            raise ValueError("Настройте ADMIN_ID, TG_API_ID, TG_API_HASH и LF_SESSION на сервере.")
        title = f"{CITIES[city]} · {NICHES[niche]} · до {limit} запросов"
        self.state = dict(phase="running", message=title, city=city, niche=niche, limit=limit)
        self.task = asyncio.create_task(self.run(city, niche, limit, title))

    async def stop(self):
        if self.state["phase"] != "running":
            raise ValueError("Сейчас поиск не идёт.")
        self.task.cancel()
        await asyncio.gather(self.task, return_exceptions=True)
        self.state.update(phase="stopped", message="Поиск остановлен.")

    async def worker(self, city, niche, limit, directory):
        process = await asyncio.create_subprocess_exec(
            sys.executable, str(ROOT / "leadfinder/mini_search.py"), city, niche, limit, str(directory),
            env={k: os.environ[k] for k in (*SECRETS, "PATH", "SYSTEMROOT", "HOME") if k in os.environ},
            stdin=asyncio.subprocess.DEVNULL)
        try:
            return await asyncio.wait_for(process.wait(), 1800)
        finally:
            if process.returncode is None:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
                await process.wait()

    async def run(self, city, niche, limit, title):
        try:
            with tempfile.TemporaryDirectory(prefix="leadfinder-") as tmp:
                directory = Path(tmp)
                code = await self.worker(city, niche, limit, directory)
                if code:
                    msg = {3: "Обновите LF_SESSION.", 4: "Лимит Telegram. Повторите позже."}
                    self.state.update(phase="error", message=msg.get(code, "Ошибка поиска. Проверьте настройки и журнал."))
                else:
                    result = json.loads((directory / "result.json").read_text("utf8"))
                    summary = f"{title}\nПроверено: {result['checked']} · Лидов: {len(result['leads'])}"
                    self.state.update(**result, phase="done", message=summary)
                    if result["leads"]:
                        csv = BufferedInputFile((directory / "leads.csv").read_bytes(), filename="leads.csv")
                        await self.bot.send_document(self.admin, csv, caption=summary)
                        return
        except asyncio.TimeoutError:
            if self.state["phase"] == "running":
                self.state.update(phase="error", message="Превышены 30 минут. Сократите число запросов.")
            else:
                self.state["message"] += "\nНе удалось доставить CSV."
        except Exception:
            logging.exception("LeadFinder worker or delivery failed")
            if self.state["phase"] == "done":
                self.state["message"] += "\nНе удалось доставить CSV."
            else:
                self.state.update(phase="error", message="Ошибка поиска. Проверьте журнал сервера.")
        try:
            await self.bot.send_message(self.admin, self.state["message"])
        except Exception:
            logging.exception("LeadFinder notification failed")

    async def priority(self,action,**params):
        from leadfinder import priority
        try:
            return await asyncio.to_thread(priority.request,action,**params)
        except ValueError:
            raise
        except Exception as exc:
            logging.warning("Priority unavailable: %s",type(exc).__name__)
            raise ValueError("Не удалось связаться с автопилотом. Повторите позже.") from None

    async def command(self, command, args):
        if os.getenv("LF_MODE") == "live":
            if command == "search":
                parts = (args or "").lower().split()
                if len(parts) not in (2,3):
                    return "Задайте тему в /mini или /search almaty food 30. /cancel снимает только тему."
                current = await self.priority("status")
                if current["tomorrow"]:
                    return "Сегодня поиск завершён. Приоритет на завтра можно задать в /mini."
                return (await self.priority("search",city=parts[0],niche=parts[1],
                                            limit=parts[2] if len(parts)==3 else "5",date=current["day"]))["message"]
            return (await self.priority("cancel" if command=="cancel" else "status"))["message"]
        if command == "search":
            parts = (args or "").lower().split()
            if not parts:
                return HELP
            if len(parts) not in (2, 3):
                return HELP
            self.start(parts[0], parts[1], parts[2] if len(parts) == 3 else "5")
        elif command == "cancel":
            await self.stop()
        return ("Идёт поиск · " if self.state["phase"] == "running" else "") + (
            self.state["message"] or "Запустите поиск через /search или /mini.")


def identity(token, data):
    try:
        auth = safe_parse_webapp_init_data(token, data)
        if auth.user and -30 <= time.time() - auth.auth_date.timestamp() <= 3600:
            return auth.user
    except (ValueError, KeyError, TypeError, OverflowError, OSError):
        pass
    raise web.HTTPUnauthorized()


def register(app, search, token, order, dashboard, public, open_screen, user_lang):
    admin_view = (ROOT / "mini_admin.html").read_text("utf8")

    async def page(request):
        return web.FileResponse(ROOT / "mini.html", headers={"Cache-Control": "no-store"})

    async def api(request):
        user = identity(token, request.headers.get("X-Telegram-Init-Data", ""))
        try:
            body = await request.json()
            if not isinstance(body, dict) or not all(isinstance(v, str) for v in body.values()):
                raise web.HTTPBadRequest()
            action = body.get("action")
            admin = bool(search.admin and user.id == search.admin)
            lang = user_lang(user.id)
            if lang not in tx.LANGS or admin:
                lang = "ru"
            ui = shop_text(lang)
            if action == "init":
                if admin and body.get("view") != "shop":
                    result = dict(admin=True, adminView=admin_view, cities=CITIES, niches=NICHES,
                                  state=search.state, panel=dashboard(1))
                else:
                    result = dict(lang=lang, ui=ui, items=pricing.catalog(lang), admin=False,
                                  currency=pricing.CURRENCIES[lang][0], preview=admin, **public())
            elif action in ("order", "brief", "payment"):
                if admin:
                    raise web.HTTPForbidden()
                if body.get("locale", lang) != lang:
                    return web.json_response(dict(error=ui["reopen"]), status=409)
                if not search.admin:
                    raise ValueError(ui["offline"])
                if action == "payment":
                    await open_screen(user.id, "payment")
                    return web.json_response(dict(message=ui["chat"]))
                if action == "brief":
                    return web.json_response(dict(message=await order(user, ui["brief"])))
                key, plan = body.get("item"), body.get("plan")
                if key not in tx.ITEMS or plan not in PLANS:
                    raise web.HTTPBadRequest()
                item = pricing.service(key, lang)
                if not item[plan]:
                    raise web.HTTPBadRequest()
                if body.get("quote") != item[plan]:
                    return web.json_response(dict(error=ui["updated"]), status=409)
                mode = plan_name(lang, plan)
                label = f"{item['name']} · {mode} · {item[plan]}"
                result = dict(message=await order(user, label))
            elif not admin:
                raise web.HTTPForbidden()
            elif action in ("search","status","cancel") and os.getenv("LF_MODE")=="live":
                if action != "status" and not body.get("day"):
                    raise ValueError("Переоткройте Mini App, чтобы выбрать дату поиска.")
                result = await search.priority(action,city=body.get("city"),niche=body.get("niche"),
                                               limit=body.get("limit"),date=body.get("day"))
            elif action == "operations":
                import operations
                try:
                    result=await asyncio.to_thread(operations.request,body)
                except ValueError:
                    raise
                except Exception as exc:
                    logging.warning("Operations unavailable: %s",type(exc).__name__)
                    return web.json_response(dict(error="Нет доступа к данным. Проверьте подключение к Neon."),status=503)
            elif action == "mailing":
                import mailing_panel
                if body.get("days") not in ("1", "7", "30", "0"):
                    raise web.HTTPBadRequest()
                try:
                    result = await mailing_panel.report(int(body["days"]))
                except Exception as exc:
                    logging.warning("Mailing panel unavailable: %s", type(exc).__name__)
                    raise web.HTTPServiceUnavailable()
            elif action == "dashboard":
                if body.get("days") not in ("1", "7", "30", "0"):
                    raise web.HTTPBadRequest()
                result = dashboard(int(body["days"]))
            elif action == "manage":
                key = body.get("screen")
                if key not in ("orders", "questions", "leads", "accounts", "buttons", "messages", "settings", "details", "ai"):
                    raise web.HTTPBadRequest()
                await open_screen(user.id, key)
                result = dict(message="Раздел открыт в чате с ботом.")
            else:
                if action == "search":
                    search.start(body.get("city"), body.get("niche"), body.get("limit"))
                elif action == "cancel":
                    await search.stop()
                elif action != "status":
                    raise web.HTTPBadRequest()
                result = search.state
        except ValueError as e:
            return web.json_response(dict(error=str(e)), status=400)
        return web.json_response(result, headers={"Cache-Control": "no-store"})

    async def shutdown(_):
        if search.task and not search.task.done():
            search.task.cancel()
            await asyncio.gather(search.task, return_exceptions=True)

    app.router.add_static("/mini/assets/", ROOT / "mini_assets")
    app.router.add_get("/mini", page)
    app.router.add_post("/mini/api", api)
    app.on_shutdown.append(shutdown)
