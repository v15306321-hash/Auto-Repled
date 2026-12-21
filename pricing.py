"""Shared customer quotes in the currency configured for the selected language."""
import asyncio
import logging
import os
from datetime import datetime, timezone, timedelta
from decimal import Decimal, ROUND_HALF_UP

import aiohttp

import bot_texts as tx

CURRENCIES = {
    "ru": ("USD", "$"), "uz": ("UZS", "so‘m"), "kk": ("KZT", "₸"),
    "ky": ("KGS", "сом"), "hy": ("AMD", "֏"), "ka": ("GEL", "₾"), "ro": ("MDL", "MDL"),
}
TERMS = {"quarterly": (3, 10), "semiannual": (6, 15)}
CBU_URL = "https://cbu.uz/ru/arkhiv-kursov-valyut/json/"
# CBU quote in UZS per unit, 19.12.2026. Used if offline at cold start.
SNAPSHOT = {"USD": "12118.67", "KZT": "26.12", "KGS": "138.54",
            "AMD": "33.83", "GEL": "4689.89", "MDL": "651.25"}


def positive(value):
    number = Decimal(str(value))
    if not number.is_finite() or not 0 < number < 10**9:
        raise ValueError("Invalid exchange rate")
    return number


def cross_rates(quotes):
    """Units of each target currency per USD, with optional fixed business rates."""
    usd = positive(quotes["USD"])
    rates = {}
    for code, _ in CURRENCIES.values():
        if code == "USD":
            rates[code] = Decimal(1)
            continue
        fixed = os.getenv("USD_TO_" + code)
        rates[code] = positive(fixed) if fixed else usd / (1 if code == "UZS" else positive(quotes[code]))
    return rates


def parse_cbu(rows):
    quotes = {}
    dates = set()
    for row in rows:
        code = row["Ccy"]
        if code in SNAPSHOT:
            dates.add(datetime.strptime(row["Date"], "%d.%m.%Y").date())
            quotes[code] = positive(row["Rate"]) / positive(row["Nominal"])
    today = datetime.now(timezone(timedelta(hours=5))).date()
    if set(quotes) != set(SNAPSHOT) or len(dates) != 1 or not 0 <= (today - min(dates)).days <= 10:
        raise ValueError("Incomplete or stale CBU exchange rates")
    return cross_rates(quotes)


RATES = cross_rates(SNAPSHOT)


async def refresh():
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=6), trust_env=True) as session:
            async with session.get(CBU_URL) as response:
                response.raise_for_status()
                rates = parse_cbu(await response.json(content_type=None))
        RATES.update(rates)
        return True
    except (aiohttp.ClientError, asyncio.TimeoutError, ArithmeticError, ValueError, KeyError, TypeError):
        logging.warning("Курсы ЦБ недоступны. Сохраняем предыдущий расчёт.", exc_info=True)
        return False


async def rate_updates(app):
    """Refresh once on startup and every six hours. Retry failed downloads in 15 minutes."""
    async def run(ok):
        while True:
            await asyncio.sleep(21600 if ok else 900)
            ok = await refresh()

    ok = await refresh()
    task = asyncio.create_task(run(ok))
    try:
        yield
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


def money(amount, lang):
    # Quotes are rounded before formatting. Discounts can leave fractional units.
    value = Decimal(amount)
    text = f"{value:,.0f}" if value == value.to_integral_value() else f"{value:,.2f}"
    text = text.replace(",", " ").replace(".", ",")
    code, symbol = CURRENCIES[lang]
    return symbol + text if code == "USD" else text + " " + symbol


def local_amount(usd, lang, monthly=False):
    amount = Decimal(usd) * RATES[CURRENCIES[lang][0]]
    step = Decimal(1)
    if monthly:
        amount = amount * Decimal("1.3") / 12
        if lang == "uz":
            step = Decimal("1E3")
        elif lang in ("ka", "ro"):
            step = Decimal("0.1")
    return amount.quantize(step, rounding=ROUND_HALF_UP)


def subscription(usd, lang):
    monthly = local_amount(usd, lang, monthly=True)
    price = tx.T[lang]["from"]
    prices = dict(monthly=price.format(p=money(monthly, lang)), deals={})
    for plan, (months, percent) in TERMS.items():
        regular = monthly * months
        saving = regular * percent / 100
        prices[plan] = price.format(p=money(regular - saving, lang))
        prices["deals"][plan] = dict(regular=money(regular, lang), saving=money(saving, lang), percent=percent)
    return prices


def service(key, lang):
    category, _, usd, only = tx.ITEMS[key]
    t = tx.T[lang]
    desc = t["desc"][key].format(extra=money(local_amount(80, lang), lang))
    once = None if only else t["from"].format(p=money(local_amount(usd, lang), lang))
    return dict(category=category, name=t["names"][key], desc=desc, once=once, **subscription(usd, lang))


def catalog(lang):
    return {key: service(key, lang) for key in tx.ITEMS}
