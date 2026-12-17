"""Сборка отчётов (CSV) из сохранённых данных поиска."""
from __future__ import annotations

import csv
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import analyze
import config

UTC = timezone.utc

# Точка с запятой: так русский Excel сразу раскладывает таблицу по колонкам (Google Таблицы определяют сами).
CSV_DELIMITER = ";"

CHANNEL_COLUMNS = [
    ("tier", "Тир"),
    ("clean", "Без сайта и бота"),
    ("city", "Город"),
    ("niche", "Ниша"),
    ("handle", "Канал"),
    ("title", "Название"),
    ("subs", "Подписчики"),
    ("last_post", "Последний пост"),
    ("posts_30d", "Постов за 30 дней"),
    ("posts_60d", "Постов за 60 дней"),
    ("median_views", "Охват поста (медиана)"),
    ("phones", "Телефоны"),
    ("contacts", "Контакты из описания"),
    ("sites", "Сайты (проверить)"),
    ("bots", "Боты (проверить)"),
    ("hubs", "Ссылки-визитки и сокращённые"),
    ("instagram", "Instagram"),
    ("venue_score", "Признаки бизнеса"),
    ("score", "Рейтинг лида"),
    ("about", "Описание"),
    ("sample", "Последний пост"),
    ("link", "Ссылка"),
]

ACCOUNT_COLUMNS = [
    ("city", "Город"),
    ("niche", "Ниша"),
    ("handle", "Аккаунт"),
    ("name", "Имя"),
    ("status", "Был(а) в сети"),
    ("biz_hours", "Рабочие часы в профиле"),
    ("biz_address", "Адрес в профиле"),
    ("phones", "Телефоны"),
    ("sites", "Сайты"),
    ("about", "О себе"),
    ("link", "Ссылка"),
]


# Excel считает формулой всё, что начинается с этих знаков, а названия и описания пишут чужие люди
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")
_USERS_OR_PHONES = re.compile(r"(@\w+|\+\d[\d ]*)(, (@\w+|\+\d[\d ]*))*")


def _cell(value):
    if isinstance(value, bool):
        return "да" if value else "нет"
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        value = ", ".join(str(v) for v in value)
    if isinstance(value, str) and value.startswith(_FORMULA_START) and not _USERS_OR_PHONES.fullmatch(value):
        return "'" + value
    return value


def write_csv(path: Path, rows: list[dict], columns: list[tuple[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8-sig") as f:   # utf-8-sig: Excel открывает без кракозябр
        w = csv.writer(f, delimiter=CSV_DELIMITER)
        w.writerow([title for _, title in columns])
        for r in rows:
            w.writerow([_cell(r.get(key)) for key, _ in columns])


def select_leads(rows: list[dict], top: int, cities: list[str] | None = None,
                 per_city_cap: int | None = None) -> list[dict]:
    """Лучшие лиды: живой канал, без сайта и бота, признаки бизнеса, нужный город."""
    good = [
        r for r in rows
        if r["tier"] and r["clean"] and r["venue_score"] >= config.MIN_VENUE_SCORE
        and (not cities or r["city"] in cities)
        and not config.blacklisted(r.get("title"), r.get("niche"))
    ]
    good.sort(key=lambda r: r["score"], reverse=True)
    if not per_city_cap:
        return good[:top]
    picked: list[dict] = []
    used: Counter = Counter()
    for r in good:
        if used[r["city"]] >= per_city_cap:
            continue
        used[r["city"]] += 1
        picked.append(r)
        if len(picked) >= top:
            break
    return picked


def summarize(rows: list[dict], leads: list[dict]) -> str:
    city_name = lambda k: config.CITIES.get(k, {}).get("name", k or "город не определён")
    lines = [f"Каналов проанализировано: {len(rows)}"]
    live = [r for r in rows if r["tier"]]
    lines.append(f"Живых (тир A или B): {len(live)}, из них без сайта и бота: {sum(1 for r in live if r['clean'])}")
    lines.append(f"В итоговом списке: {len(leads)}")
    by_city = Counter(city_name(r["city"]) for r in leads)
    if by_city:
        lines.append("По городам: " + ", ".join(f"{c} — {n}" for c, n in by_city.most_common()))
    by_tier = Counter(r["tier"] for r in leads)
    if by_tier:
        lines.append("По тирам: " + ", ".join(f"{t} — {n}" for t, n in sorted(by_tier.items())))
    return "\n".join(lines)


def build(state_candidates: dict, out_dir: Path, niches: list[str], top: int = 100,
          cities: list[str] | None = None, per_city_cap: int | None = None,
          now: datetime | None = None) -> str:
    """Пишет leads_top.csv, leads_all_live.csv и leads_accounts.csv; возвращает сводку."""
    now = now or datetime.now(UTC)
    channels = [c for c in state_candidates.values() if c.get("kind") == "channel" and c.get("enriched")]
    rows = [analyze.analyze_channel(c, now, niches) for c in channels]
    leads = select_leads(rows, top, cities, per_city_cap)
    live = sorted((r for r in rows if r["tier"]), key=lambda r: r["score"], reverse=True)
    write_csv(out_dir / "leads_top.csv", leads, CHANNEL_COLUMNS)
    write_csv(out_dir / "leads_all_live.csv", live, CHANNEL_COLUMNS)

    accounts = [c for c in state_candidates.values() if c.get("kind") == "user" and c.get("enriched")]
    acc_rows = [analyze.analyze_account(c, now, niches) for c in accounts]
    acc_rows = [r for r in acc_rows if r["alive"] and r["clean"] and (r["biz_hours"] or r["biz_address"] or r["venue_score"] >= 1)]
    acc_rows.sort(key=lambda r: (r["biz_hours"] or bool(r["biz_address"]), r["venue_score"]), reverse=True)
    write_csv(out_dir / "leads_accounts.csv", acc_rows, ACCOUNT_COLUMNS)

    text = summarize(rows, leads) + f"\nЛичных аккаунтов заведений (активных, без сайта): {len(acc_rows)}"
    (out_dir / "summary.txt").write_text(text + "\n", encoding="utf-8")
    return text
