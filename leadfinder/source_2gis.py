"""Optional, contract-authorized 2GIS discovery of public Telegram links.

No API calls by default. It does not send messages, scrape pages, add contacts,
or create synthetic candidates. The normal Telegram checks decide eligibility.
"""
from __future__ import annotations

import asyncio
from datetime import date
import json
import logging
import os
import re
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, build_opener

LOG = logging.getLogger("leadfinder")
ENDPOINT = "https://catalog.api.2gis.com/3.0/items"
PAGE_SIZE = 20
MAX_BYTES = 512 * 1024
MAX_RESOLVES = 3
USERNAME = re.compile(r"[A-Za-z][A-Za-z0-9_]{4,31}")
RESERVED = {"joinchat", "share", "addstickers", "addemoji", "proxy", "socks", "login", "iv", "boost", "giftcode"}


def settings(env=os.environ):
    # Require specific opt-in and an agreement permitting retention of results
    # in the CRM/lead database; a normal Places API subscription is insufficient.
    if env.get("LF_2GIS_ENABLED") != "1" or env.get("LF_2GIS_LICENSED") != "yes":
        return None
    key = env.get("LF_2GIS_API_KEY", "").strip()
    region = env.get("LF_2GIS_REGION_ID", "").strip()
    city = env.get("LF_2GIS_CITY", "tashkent").strip()
    if not key or not region.isascii() or not region.isdigit() or not city:
        return None
    return key, region, city


def handle(value):
    if not isinstance(value, str):
        return None
    try:
        url = urlsplit(value.strip())
    except ValueError:
        return None
    if url.scheme != "https" or url.netloc.casefold() not in {"t.me", "telegram.me"}:
        return None
    if url.query or url.fragment:
        return None
    username = url.path.strip("/")
    if url.path not in {"/" + username, "/" + username + "/"}:
        return None
    if not USERNAME.fullmatch(username) or username.casefold() in RESERVED:
        return None
    return username.casefold()


def handles(payload):
    if not isinstance(payload, dict):
        raise ValueError("Invalid 2GIS response")
    meta, result = payload.get("meta"), payload.get("result")
    if not isinstance(meta, dict) or meta.get("code") != 200 or not isinstance(result, dict):
        raise ValueError("2GIS returned a non-success response")
    items = result.get("items")
    if not isinstance(items, list):
        raise ValueError("Invalid 2GIS items")
    found = set()
    for item in items[:PAGE_SIZE]:
        if not isinstance(item, dict):
            continue
        for group in item.get("contact_groups") or []:
            if not isinstance(group, dict):
                continue
            for contact in group.get("contacts") or []:
                if not isinstance(contact, dict):
                    continue
                for field in ("value", "url", "text"):
                    user = handle(contact.get(field))
                    if user:
                        found.add(user)
    return sorted(found)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("Unexpected 2GIS redirect")


def fetch(key, region, query, opener=None):
    opener = opener or build_opener(NoRedirect()).open
    params = urlencode(dict(key=key, region_id=region, q=query, type="branch",
                            fields="items.contact_groups", page=1, page_size=PAGE_SIZE))
    # Exactly one bounded request; no pagination or retries. Never log URL,
    # response, credentials, businesses, or handles.
    with opener(ENDPOINT + "?" + params, timeout=12) as response:
        if response.geturl().split("?", 1)[0] != ENDPOINT:
            raise ValueError("Unexpected response endpoint")
        raw = response.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("2GIS response too large")
    return handles(json.loads(raw))


def unseen(found, candidates, queries_done):
    known = {str(c.get("username") or "").casefold() for c in candidates.values()}
    return [u for u in dict.fromkeys(found)
            if u not in known and "2gis:@" + u not in queries_done][:MAX_RESOLVES]


async def discover(client, state, batch, cities, niches, *, finder, with_accounts=True):
    cfg = settings()
    if not cfg or not os.getenv("LF_EPOCH") or not os.getenv("LF_RUNTIME"):
        return
    import cloud_guard
    import config
    import quota
    from telethon import errors, functions, types

    key, region, city = cfg
    day = batch.get("day")
    if day != quota.today() or city not in cities or city not in config.CITIES:
        return
    if batch.get("2gis"):
        return
    choices = [n for n in niches if n in config.NICHES and n not in config.EXCLUDED_NICHES
               and config.NICHES[n].get("words")]
    if not choices:
        return
    if quota.search_full(getattr(state, "limits", None)):
        return

    today = date.fromisoformat(day)
    niche = choices[(today.day - 1) % len(choices)]
    stats = batch["2gis"] = dict(status="reserved")
    # Namespace distinct from greetings/channel reservations. Reserve BEFORE a
    # call; an ambiguous result or process crash is never made into extra quota.
    try:
        cloud_guard.reserve("2gis-search-day-v1", day)
    except cloud_guard.AlreadyReserved:
        stats["status"] = "already_reserved"
        return
    except Exception as exc:
        stats["status"] = "reservation_error"
        LOG.warning("LF 2gis reservation error: %s", type(exc).__name__)
        return
    stats.update(requests=0, lookup_attempts=0, added=0)
    try:
        cloud_guard.reserve("2gis-search-month-v1", day[:7], region, city, niche)
    except cloud_guard.AlreadyReserved:
        stats["status"] = "monthly_repeat"
        return
    except Exception as exc:
        stats["status"] = "reservation_error"
        LOG.warning("LF 2gis reservation error: %s", type(exc).__name__)
        return
    if quota.search_full(getattr(state, "limits", None)):
        stats["status"] = "budget"
        return

    query = config.NICHES[niche]["words"][0]
    try:
        stats["requests"] = 1
        found = await asyncio.to_thread(fetch, key, region, query)
    except Exception as exc:
        stats["status"] = "api_error"
        LOG.warning("LF 2gis API error: %s", type(exc).__name__)
        return

    for user in unseen(found, state.candidates, state.queries_done):
        if quota.search_full(getattr(state, "limits", None)):
            stats["status"] = "budget"
            break
        # Durable cross-run/ cross-day dedup. Failed/ambiguous lookups are not
        # retried automatically; no extra Telegram request to try another account.
        try:
            cloud_guard.reserve("2gis-handle-v1", user)
        except cloud_guard.AlreadyReserved:
            continue
        except Exception as exc:
            stats["status"] = "reservation_error"
            LOG.warning("LF 2gis reservation error: %s", type(exc).__name__)
            break
        state.queries_done.add("2gis:@" + user)
        stats["lookup_attempts"] += 1
        try:
            result = await finder.tg_call(client, functions.contacts.ResolveUsernameRequest(user))
        except (errors.UsernameInvalidError, errors.UsernameNotOccupiedError):
            continue
        except (finder.FloodTooLong, *finder.ACCOUNT_BROKEN):
            stats["status"] = "telegram_wait"
            raise
        except Exception as exc:
            stats["status"] = "telegram_error"
            LOG.warning("LF 2gis Telegram lookup error: %s", type(exc).__name__)
            break
        peer = result.peer
        if isinstance(peer, types.PeerChannel):
            for ch in result.chats:
                if ch.id == peer.channel_id:
                    stats["added"] += finder.add_channel(state, ch, "2gis:@" + user, niche, city)
                    break
        elif with_accounts and isinstance(peer, types.PeerUser):
            for account in result.users:
                if account.id == peer.user_id:
                    stats["added"] += finder.add_user(state, account, "2gis:@" + user, niche, city)
                    break
        await finder.sleep(2)
    if stats["status"] == "reserved":
        stats["status"] = "done"
    LOG.info("LF 2gis outcome=%s requests=%d lookup_attempts=%d added=%d",
             stats["status"], stats["requests"], stats["lookup_attempts"], stats["added"])
