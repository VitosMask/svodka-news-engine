import hashlib
import html
import json
import logging
import os
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import feedparser
import requests

ROOT = Path(__file__).parent
DB_PATH = Path(os.getenv("DATABASE_PATH", ROOT / "news.sqlite3"))
SOURCES_PATH = ROOT / "config" / "sources.json"
BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
CHANNEL_ID = os.getenv("TELEGRAM_CHANNEL_ID")
MAX_PER_RUN = int(os.getenv("MAX_POSTS_PER_RUN", "5"))
MAX_AGE_HOURS = int(os.getenv("MAX_AGE_HOURS", "36"))

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


def clean_text(value: str) -> str:
    value = re.sub(r"<[^>]+>", " ", value or "")
    value = html.unescape(value)
    return re.sub(r"\s+", " ", value).strip()


def entry_datetime(entry):
    parsed = entry.get("published_parsed") or entry.get("updated_parsed")
    if parsed:
        return datetime(*parsed[:6], tzinfo=timezone.utc)
    return None


def init_db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS seen (
                url TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                source TEXT NOT NULL,
                seen_at TEXT NOT NULL
            )
        """)
        conn.commit()


def was_seen(url: str) -> bool:
    with sqlite3.connect(DB_PATH) as conn:
        return conn.execute("SELECT 1 FROM seen WHERE url = ?", (url,)).fetchone() is not None


def mark_seen(url: str, title: str, source: str):
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            "INSERT OR IGNORE INTO seen(url, title, source, seen_at) VALUES (?, ?, ?, ?)",
            (url, title, source, datetime.now(timezone.utc).isoformat())
        )
        conn.commit()


def send_to_telegram(text: str):
    response = requests.post(
        f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
        json={
            "chat_id": CHANNEL_ID,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": False
        },
        timeout=20
    )
    response.raise_for_status()
    payload = response.json()
    if not payload.get("ok"):
        raise RuntimeError(f"Telegram API error: {payload}")
    return payload


def format_post(source: str, title: str, summary: str, url: str, category: str):
    safe_source = html.escape(source)
    safe_title = html.escape(title)
    safe_summary = html.escape(summary[:650])
    safe_url = html.escape(url, quote=True)
    safe_category = html.escape(category)
    body = f"📰 <b>{safe_title}</b>\n\n"
    if safe_summary:
        body += f"{safe_summary}\n\n"
    body += f"📌 {safe_category}\n🗞 Источник: {safe_source}\n<a href=\"{safe_url}\">Читать первоисточник</a>\n\n"
    body += "<i>СВОДКА — новости без информационного шума</i>"
    return body


def main():
    if not BOT_TOKEN or not CHANNEL_ID:
        raise RuntimeError("Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHANNEL_ID in environment secrets.")

    init_db()
    sources = json.loads(SOURCES_PATH.read_text(encoding="utf-8"))["sources"]
    collected = []
    cutoff = datetime.now(timezone.utc) - timedelta(hours=MAX_AGE_HOURS)

    for source in sources:
        try:
            feed = feedparser.parse(source["url"], request_headers={"User-Agent": "SvodkaNewsBot/0.1"})
            if feed.bozo and not feed.entries:
                logging.warning("Feed failed: %s (%s)", source["name"], feed.bozo_exception)
                continue
            for entry in feed.entries[:20]:
                title = clean_text(entry.get("title", ""))
                url = entry.get("link", "").strip()
                if not title or not url or was_seen(url):
                    continue
                published = entry_datetime(entry)
                if published and published < cutoff:
                    mark_seen(url, title, source["name"])
                    continue
                summary = clean_text(entry.get("summary", "") or entry.get("description", ""))
                collected.append({
                    "source": source["name"],
                    "category": source["category"],
                    "title": title,
                    "summary": summary,
                    "url": url,
                    "published": published or datetime.min.replace(tzinfo=timezone.utc)
                })
        except Exception:
            logging.exception("Could not process source %s", source["name"])

    collected.sort(key=lambda item: item["published"], reverse=True)

    # On the first run, establish a baseline instead of flooding the channel with old headlines.
    with sqlite3.connect(DB_PATH) as conn:
        known_count = conn.execute("SELECT COUNT(*) FROM seen").fetchone()[0]
    if known_count == 0:
        for item in collected:
            mark_seen(item["url"], item["title"], item["source"])
        logging.info("First run: saved %s existing items as baseline; no posts sent.", len(collected))
        return

    posted = 0
    for item in collected:
        if posted >= MAX_PER_RUN:
            break
        try:
            send_to_telegram(format_post(
                item["source"], item["title"], item["summary"],
                item["url"], item["category"]
            ))
            mark_seen(item["url"], item["title"], item["source"])
            posted += 1
            logging.info("Published: %s", item["title"])
        except Exception:
            logging.exception("Failed to publish: %s", item["title"])

    logging.info("Run complete. Published %s posts.", posted)


if __name__ == "__main__":
    main()
