"""Анализ каналов без обращения к сети: ссылки, телефоны, город, ликвидность.

Все функции чистые: на вход текст и даты, на выход таблица признаков.
Поэтому их можно проверить тестами и пересчитать без повторных запросов в Telegram.
"""
from __future__ import annotations

import math
import re
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlparse

import config

UTC = timezone.utc

# ---------------------------------------------------------------- ссылки

SCHEME_URL = re.compile(r"https?://[^\s<>()\[\]\"'«»]+", re.I)
_TLDS = (
    "uz|com|ru|net|org|info|biz|me|io|app|shop|store|site|online|kz|kg|tj|ly|cc|at|bio|ee|"
    "co|tv|xyz|pro|club|cafe|menu|food|web|link|page|website|space|top|ai|dev"
)
BARE_URL = re.compile(
    r"(?<![\w@./:-])((?:www\.)?[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    r"(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*\.(?:" + _TLDS + r")"
    r"(?:/[^\s<>()\[\]\"'«»]*)?)(?![\w-])",
    re.I,
)
MENTION = re.compile(r"(?<![\w@/.])@([A-Za-z][A-Za-z0-9_]{3,31})(?![\w@])")
_TRAIL = ".,;:!?)]}»“”'\"…"

TG_HOSTS = {"t.me", "telegram.me", "telegram.dog", "telesco.pe"}
TG_SERVICE_PATHS = {"s", "c", "joinchat", "addlist", "addstickers", "share", "proxy", "socks",
                    "iv", "boost", "m", "addemoji", "setlanguage", "login"}
SOCIAL_HOSTS = {
    "instagram.com", "instagr.am", "facebook.com", "fb.com", "fb.me", "m.me", "youtube.com",
    "youtu.be", "tiktok.com", "vm.tiktok.com", "wa.me", "whatsapp.com", "vk.com", "ok.ru",
    "twitter.com", "x.com", "linkedin.com", "threads.net", "pinterest.com", "snapchat.com",
}
MAP_HOSTS = {"maps.app.goo.gl", "g.page", "waze.com", "2gis.uz", "2gis.ru", "2gis.com",
             "go.2gis.com", "maps.google.com", "maps.yandex.ru", "maps.yandex.uz", "yandex.uz.maps"}
YANDEX_HOSTS = {"yandex.uz", "yandex.ru", "yandex.com", "yandex.kz", "yandex.by"}
AGGREGATOR_HOSTS = {"wolt.com", "glovoapp.com", "express24.uz", "express24.io", "chocofood.kz",
                    "eda.yandex.uz", "eda.yandex.ru", "eda.yandex.com", "booking.com",
                    "tripadvisor.com", "tripadvisor.ru", "airbnb.com", "olx.uz", "uzum.uz"}
HUB_HOSTS = {"linktr.ee", "taplink.cc", "taplink.at", "bio.site", "lnk.bio", "linktree.com",
             "beacons.ai", "campsite.bio", "solo.to", "allmylinks.com", "link.bio"}
SHORT_HOSTS = {"bit.ly", "clck.ru", "vk.cc", "tinyurl.com", "cutt.ly", "goo.gl", "t.ly", "is.gd",
               "ow.ly", "rb.gy", "shorturl.at", "tiny.cc"}
CONTENT_HOSTS = {"telegra.ph", "graph.org", "docs.google.com", "drive.google.com", "forms.gle",
                 "disk.yandex.ru", "disk.yandex.uz", "yadi.sk", "dropbox.com", "wikipedia.org",
                 "gov.uz", "lex.uz", "soliq.uz", "comments.bot", "iticket.uz"}

LINK_KINDS = ("site", "bot", "hub", "short", "social", "map", "aggregator", "content", "telegram")


def _clean_url(url: str) -> str:
    return url.strip().rstrip(_TRAIL)


def extract_urls(text: str | None) -> list[str]:
    """Все ссылки из текста: с http(s) и «голые» вида cafe.uz или www.cafe.uz/menu."""
    if not text:
        return []
    found: list[str] = []
    spans: list[tuple[int, int]] = []
    for m in SCHEME_URL.finditer(text):
        found.append(_clean_url(m.group(0)))
        spans.append(m.span())
    for m in BARE_URL.finditer(text):
        if any(a <= m.start() < b for a, b in spans):
            continue
        found.append(_clean_url(m.group(1)))
    out: list[str] = []
    seen: set[str] = set()
    for u in found:
        k = u.lower()
        if u and k not in seen:
            seen.add(k)
            out.append(u)
    return out


def extract_mentions(text: str | None) -> list[str]:
    """@username из текста, без повторов, в порядке появления."""
    if not text:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for m in MENTION.finditer(text):
        name = m.group(1)
        if name.lower() not in seen:
            seen.add(name.lower())
            out.append(name)
    return out


def is_bot_name(name: str) -> bool:
    n = name.lower()
    return n.endswith("bot") and len(n) > 4


def _split_url(url: str) -> tuple[str, str, str]:
    raw = url.strip()
    try:
        p = urlparse(raw if "://" in raw else "http://" + raw)
        host = (p.hostname or "").lower()
    except ValueError:
        return "", "", ""
    if host.startswith("www."):
        host = host[4:]
    return host, p.path or "", p.query or ""


def _host_in(host: str, domains: set[str]) -> bool:
    return any(host == d or host.endswith("." + d) for d in domains)


def classify_url(url: str) -> tuple[str, str]:
    """(вид, подпись). Вид: site, bot, hub, short, social, map, aggregator, content, telegram."""
    raw = url.strip()
    if raw.lower().startswith("tg:"):
        dom = (parse_qs(urlparse(raw).query).get("domain") or [""])[0]
        return ("bot" if is_bot_name(dom) else "telegram"), dom
    host, path, query = _split_url(raw)
    if not host:
        return "content", raw
    if host in TG_HOSTS:
        segs = [s for s in path.split("/") if s]
        if not segs:
            return "telegram", ""
        first = segs[0]
        if first.lower() in TG_SERVICE_PATHS or first.startswith("+"):
            return "telegram", first
        low = query.lower()
        if is_bot_name(first) or "start=" in low or "startapp" in low or "startattach" in low:
            return "bot", first
        if len(segs) >= 2 and not segs[1].isdigit():
            return "bot", first            # t.me/<bot>/<mini app>
        return "telegram", first
    if host == "google.com" and path.startswith("/maps"):
        return "map", host
    if host == "goo.gl" and path.startswith("/maps"):
        return "map", host
    if host in YANDEX_HOSTS and (path.startswith("/maps") or path.startswith("/navi")):
        return "map", host
    if _host_in(host, MAP_HOSTS):
        return "map", host
    if _host_in(host, SOCIAL_HOSTS):
        return "social", host
    if _host_in(host, AGGREGATOR_HOSTS):
        return "aggregator", host
    if _host_in(host, HUB_HOSTS):
        return "hub", host
    if _host_in(host, SHORT_HOSTS):
        return "short", host
    if _host_in(host, CONTENT_HOSTS):
        return "content", host
    return "site", host


def summarize_links(urls: list[str], mentions: list[str]) -> dict[str, list[str]]:
    """Ссылки по видам. Для сайтов оставляем домены, для остальных сами ссылки."""
    res: dict[str, list[str]] = {k: [] for k in LINK_KINDS}
    for u in urls:
        kind, label = classify_url(u)
        item = label if kind == "site" else u
        if item and item not in res[kind]:
            res[kind].append(item)
    for name in mentions:
        if is_bot_name(name):
            item = "@" + name
            if item not in res["bot"]:
                res["bot"].append(item)
    return res


# ---------------------------------------------------------------- телефоны

_PHONE_INTL = re.compile(
    r"(?<!\d)\+?\s*998[\s\-().]*(\d{2})[\s\-().]*(\d{3})[\s\-.]*(\d{2})[\s\-.]*(\d{2})(?!\d)"
)
_PHONE_LOCAL = re.compile(
    r"(?<![\d+])\(?(9[0-9]|8[0-9]|7[0-9]|6[0-9]|33|55)\)?[\s\-.]*(\d{3})[\s\-.]*(\d{2})[\s\-.]*(\d{2})(?!\d)"
)
# Номера других стран поиска, только с кодом страны: код -> сколько цифр после него
_FOREIGN_LEN = {"7": 10, "996": 9, "374": 8, "995": 9, "373": 8}
_PHONE_FOREIGN = re.compile(r"(?<![\d+])\+\s*(7|996|374|995|373)((?:[\s\-().]*\d){8,10})(?!\d)")
_PHONE_HINT = re.compile(r"тел|tel|☎|📞|бронь|заказ|bron|buyurtma|звони|контакт|whatsapp|phone|номер", re.I)


def extract_phones(text: str | None) -> list[str]:
    """Номера в виде +998XXXXXXXXX. Короткие 9-значные (узбекские) берём только рядом со словами «тел/бронь/заказ».
    Номера Казахстана (+77…), Кыргызстана, Армении, Грузии и Молдовы — только с кодом страны."""
    if not text:
        return []
    out: list[str] = []
    for line in text.splitlines() or [text]:
        for m in _PHONE_INTL.finditer(line):
            num = "+998" + "".join(m.groups())
            if num not in out:
                out.append(num)
        for m in _PHONE_FOREIGN.finditer(line):
            code, rest = m.group(1), re.sub(r"\D", "", m.group(2))
            if len(rest) != _FOREIGN_LEN[code] or (code == "7" and not rest.startswith("7")):
                continue                                  # +7 9… — это Россия, туда не пишем
            num = f"+{code}{rest}"
            if num not in out:
                out.append(num)
        if _PHONE_HINT.search(line):
            stripped = _PHONE_FOREIGN.sub(" ", _PHONE_INTL.sub(" ", line))
            for m in _PHONE_LOCAL.finditer(stripped):
                num = "+998" + "".join(m.groups())
                if num not in out:
                    out.append(num)
    return out


# ---------------------------------------------------------------- город, ниша

_CITY_RX: dict[str, re.Pattern] = {}


def _city_regexes() -> dict[str, re.Pattern]:
    if not _CITY_RX:
        for key, c in config.CITIES.items():
            _CITY_RX[key] = re.compile("|".join(c["patterns"]), re.I)
    return _CITY_RX


def guess_city(title: str, about: str, texts: list[str]) -> str | None:
    """Город по тексту: упоминание в названии/описании весит втрое больше, чем в постах."""
    head = f"{title}\n{about}"
    best, best_score = None, 0
    for key, rx in _city_regexes().items():
        score = 3 * min(len(rx.findall(head)), 2) + min(sum(len(rx.findall(t)) for t in texts), 6)
        if score > best_score:
            best, best_score = key, score
    return best if best_score >= 3 else None


def keyword_hits(text_lower: str, keywords: list[str]) -> int:
    return sum(1 for k in keywords if k in text_lower)


def best_niche(text: str, niches: list[str]) -> tuple[str | None, int]:
    low = text.lower()
    best, score = None, 0
    for nk in niches:
        s = keyword_hits(low, config.NICHES[nk]["keywords"]) if nk in config.NICHES else 0
        if s > score:
            best, score = nk, s
    return best, score


# ---------------------------------------------------------------- активность

def parse_dt(value) -> datetime:
    dt = value if isinstance(value, datetime) else datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def tier_of(age_days: int | None, posts_60d: int) -> str | None:
    if age_days is None:
        return None
    if age_days <= config.LIVE_MAX_AGE_DAYS and posts_60d >= config.LIVE_MIN_POSTS_60D:
        return "A"
    if age_days <= config.WEAK_MAX_AGE_DAYS and posts_60d >= config.WEAK_MIN_POSTS_60D:
        return "B"
    return None


def _median(values: list[int]) -> int:
    if not values:
        return 0
    s = sorted(values)
    n = len(s)
    return int(s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2)


def analyze_channel(c: dict, now: datetime, niches: list[str]) -> dict:
    """Строка отчёта по одному каналу из сохранённых данных."""
    msgs = c.get("msgs") or []
    own = [m for m in msgs if not m.get("fwd")]
    dts = sorted((parse_dt(m["date"]) for m in own), reverse=True)
    last = dts[0] if dts else None
    age = (now - last).days if last else None
    posts_30 = sum(1 for d in dts if (now - d).days <= 30)
    posts_60 = sum(1 for d in dts if (now - d).days <= 60)
    views = [m["views"] for m in own if m.get("views")]

    about = c.get("about") or ""
    title = c.get("title") or ""
    texts = [m.get("text") or "" for m in own]
    urls = extract_urls(about)
    mentions = extract_mentions(about)
    for m in own:
        urls.extend(m.get("urls") or [])
        mentions.extend(m.get("mentions") or [])
    links = summarize_links(urls, mentions)

    phones: list[str] = []
    for p in extract_phones(about) + [p for m in own for p in (m.get("phones") or [])]:
        if p not in phones:
            phones.append(p)

    own_name = (c.get("username") or "").lower()
    contacts: list[str] = []
    for name in mentions:
        if name.lower() != own_name and not is_bot_name(name) and name.lower() not in [x.lower() for x in contacts]:
            contacts.append(name)

    blob = "\n".join([title, about] + texts)
    niche, venue_score = best_niche(blob, niches)
    city = guess_city(title, about, texts) or c.get("city_hint")
    tier = tier_of(age, posts_60)
    clean = not links["site"] and not links["bot"]
    subs = c.get("subs") or 0
    med_views = _median(views)

    sample = ""
    for m in own:
        if (m.get("text") or "").strip():
            sample = " ".join(m["text"].split())[:140]
            break

    row = {
        "key": c.get("key"),
        "handle": "@" + (c.get("username") or ""),
        "link": "https://t.me/" + (c.get("username") or ""),
        "title": title,
        "subs": subs,
        "last_post": last.date().isoformat() if last else "",
        "age_days": age,
        "posts_30d": posts_30,
        "posts_60d": posts_60,
        "median_views": med_views,
        "tier": tier,
        "clean": clean,
        "sites": links["site"][:3],
        "bots": links["bot"][:3],
        "hubs": (links["hub"] + links["short"])[:3],
        "instagram": [u for u in links["social"] if "instagram" in u][:1],
        "phones": phones[:4],
        "contacts": contacts[:4],
        "city": city,
        "niche": niche or (c.get("niches") or [None])[0],
        "venue_score": venue_score,
        "about": " ".join(about.split())[:160],
        "sample": sample,
        "status": c.get("error") or ("ok" if own else "нет постов"),
    }
    row["score"] = lead_score(row)
    return row


def lead_score(row: dict) -> float:
    """Чем выше, тем лучше лид. Грубая эвристика: свежесть, охват, чистота, наличие телефона."""
    if not row.get("tier"):
        return 0.0
    s = 100.0 if row["tier"] == "A" else 50.0
    s += min(row.get("posts_60d") or 0, 20)
    s += min((row.get("median_views") or 0) / 50.0, 20.0)
    s += min(math.log10((row.get("subs") or 0) + 1) * 5.0, 20.0)
    s += min((row.get("venue_score") or 0) * 3, 15)
    s += 10 if row.get("phones") else 0
    s += 15 if row.get("clean") else -40
    return round(s, 1)


# ---------------------------------------------------------------- личные аккаунты

ALIVE_STATUSES = {"UserStatusOnline", "UserStatusRecently", "UserStatusLastWeek"}
STATUS_RU = {
    "UserStatusOnline": "в сети",
    "UserStatusRecently": "недавно",
    "UserStatusLastWeek": "на этой неделе",
    "UserStatusLastMonth": "в этом месяце",
    "UserStatusEmpty": "давно или скрыт",
    "UserStatusOffline": "был(а) в сети",
}


def analyze_account(c: dict, now: datetime, niches: list[str]) -> dict:
    status = c.get("status") or "UserStatusEmpty"
    was = c.get("was_online")
    alive = status in ALIVE_STATUSES
    if status == "UserStatusOffline" and was:
        alive = (now - parse_dt(was)).days <= 14
    name = " ".join(x for x in [c.get("first_name"), c.get("last_name")] if x)
    about = c.get("about") or ""
    blob = f"{name}\n{about}\n{c.get('biz_address') or ''}"
    niche, venue_score = best_niche(blob, niches)
    urls = extract_urls(about)
    links = summarize_links(urls, extract_mentions(about))
    return {
        "key": c.get("key"),
        "handle": "@" + (c.get("username") or ""),
        "link": "https://t.me/" + (c.get("username") or ""),
        "name": name,
        "status": STATUS_RU.get(status, status) + (f" ({was[:10]})" if status == "UserStatusOffline" and was else ""),
        "alive": alive,
        "biz_hours": bool(c.get("biz_hours")),
        "biz_address": c.get("biz_address") or "",
        "about": " ".join(about.split())[:160],
        "phones": extract_phones(about)[:3],
        "sites": links["site"][:2],
        "clean": not links["site"],
        "city": guess_city(name, about + "\n" + (c.get("biz_address") or ""), []) or c.get("city_hint"),
        "niche": niche or (c.get("niches") or [None])[0],
        "venue_score": venue_score,
    }
