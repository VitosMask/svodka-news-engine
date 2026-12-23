import difflib
import html
import json
import logging
import os
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import feedparser
import requests

ROOT = Path(__file__).parent
DB_PATH = Path(os.getenv("DATABASE_PATH", ROOT / "news.sqlite3"))
SOURCES_PATH = ROOT / "config" / "sources.json"
BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
CHANNEL_ID = os.getenv("TELEGRAM_CHANNEL_ID")
MAX_AGE_HOURS = int(os.getenv("MAX_AGE_HOURS", "36"))
MAX_URGENT_PER_RUN = int(os.getenv("MAX_URGENT_PER_RUN", "10"))
SCHEDULE_CRON = os.getenv("SCHEDULE_CRON", "")
MSK = ZoneInfo("Europe/Moscow")

# High-confidence urgent markers only. This is a rule-based first version, not an AI fact-checker.
URGENT_RE = re.compile(
    r"\b(срочно|экстренно|чрезвычайное происшествие|теракт|"
    r"массовая стрельба|взрыв|крушение|аварийная посадка|"
    r"обрушение|эвакуация|ракетн\w* удар|объявлен режим чс|"
    r"закрыт аэропорт|перекрыт мост|режим беспилотной опасности)\b",
    re.IGNORECASE,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


def clean_text(value):
    value = re.sub(r"<[^>]+>", " ", value or "")
    return re.sub(r"\s+", " ", html.unescape(value)).strip()


def entry_datetime(entry):
    parsed = entry.get("published_parsed") or entry.get("updated_parsed")
    return datetime(*parsed[:6], tzinfo=timezone.utc) if parsed else None


def normalized_title(value):
    value = (value or "").lower().replace("ё", "е")
    value = re.sub(r"[^а-яa-z0-9]+", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def is_duplicate_title(title, known_titles):
    candidate = normalized_title(title)
    if len(candidate) < 18:
        return False
    for known in known_titles:
        other = normalized_title(known)
        if candidate == other:
            return True
        if min(len(candidate), len(other)) >= 24 and difflib.SequenceMatcher(None, candidate, other).ratio() >= 0.90:
            return True
    return False


def init_db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS seen (
            url TEXT PRIMARY KEY, title TEXT NOT NULL, source TEXT NOT NULL,
            seen_at TEXT NOT NULL)""")
        conn.execute("""CREATE TABLE IF NOT EXISTS pending (
            url TEXT PRIMARY KEY, title TEXT NOT NULL, summary TEXT NOT NULL,
            source TEXT NOT NULL, category TEXT NOT NULL, published TEXT NOT NULL,
            urgent INTEGER NOT NULL DEFAULT 0, queued_at TEXT NOT NULL,
            image_url TEXT NOT NULL DEFAULT '')""")
        columns = {row[1] for row in conn.execute("PRAGMA table_info(pending)").fetchall()}
        if "image_url" not in columns:
            conn.execute("ALTER TABLE pending ADD COLUMN image_url TEXT NOT NULL DEFAULT ''")
        conn.execute("""CREATE TABLE IF NOT EXISTS state (
            key TEXT PRIMARY KEY, value TEXT NOT NULL)""")
        conn.commit()


def state_get(key):
    with sqlite3.connect(DB_PATH) as conn:
        row = conn.execute("SELECT value FROM state WHERE key=?", (key,)).fetchone()
        return row[0] if row else None


def state_set(key, value):
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("INSERT OR REPLACE INTO state(key,value) VALUES (?,?)", (key, value))
        conn.commit()


def send_to_telegram(message, image_url=""):
    if image_url:
        try:
            response = requests.post(
                f"https://api.telegram.org/bot{BOT_TOKEN}/sendPhoto",
                data={"chat_id": CHANNEL_ID, "photo": image_url,
                      "caption": message[:1024], "parse_mode": "HTML"},
                timeout=35,
            )
            response.raise_for_status()
            payload = response.json()
            if payload.get("ok"):
                return payload
            logging.warning("Telegram rejected image; falling back to text: %s", payload)
        except Exception:
            logging.exception("Image delivery failed; falling back to text")
    response = requests.post(
        f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
        json={"chat_id": CHANNEL_ID, "text": message, "parse_mode": "HTML",
              "disable_web_page_preview": True},
        timeout=25,
    )
    response.raise_for_status()
    payload = response.json()
    if not payload.get("ok"):
        raise RuntimeError(f"Telegram API error: {payload}")
    return payload


def format_post(item, urgent=False, hourly=False):
    title = html.escape(item["title"])
    summary = html.escape(item["summary"][:350])
    source = html.escape(item["source"])
    category = html.escape(item["category"])
 
    if urgent:
        heading = "🚨 <b>СРОЧНО | сВОДКА</b>"
        lead = ""
    elif hourly:
        heading = "🥃 <b>сВОДКА | ГЛАВНОЕ ЗА ЧАС</b>"
        lead = "Самое заметное событие этого часа — коротко и по делу."
    else:
        heading = "📰 <b>сВОДКА</b>"
        lead = "Главное — без лишней воды."

    message = f"{heading}\n\n<b>{title}</b>\n\n"
    if summary:
        message += f"{summary}\n\n"
    message += (
        f"📍 {category}\n"
        f"🗞 Источник: {source}"
    )
    if lead:
        message += f"\n\n<i>{lead}</i>"
    return message


def fetch_new_items(sources):
    cutoff = datetime.now(timezone.utc) - timedelta(hours=MAX_AGE_HOURS)
    collected = []
    for source in sources:
        try:
            feed = feedparser.parse(
                source["url"], request_headers={"User-Agent": "SvodkaNewsBot/0.2"}
            )
            if feed.bozo and not feed.entries:
                logging.warning("Feed failed: %s (%s)", source["name"], feed.bozo_exception)
                continue
            for entry in feed.entries[:30]:
                title = clean_text(entry.get("title", ""))
                url = (entry.get("link") or "").strip()
                if not title or not url:
                    continue
                published = entry_datetime(entry)
                if published and published < cutoff:
                    continue
                summary = clean_text(entry.get("summary", "") or entry.get("description", ""))
                image_url = ""
                for enclosure in (entry.get("enclosures", []) or []):
                    candidate = enclosure.get("href") or enclosure.get("url", "")
                    mime = enclosure.get("type", "")
                    if candidate and (mime.startswith("image/") or re.search(r"\.(jpg|jpeg|png|webp)(?:\?|$)", candidate, re.I)):
                        image_url = candidate
                        break
                if not image_url:
                    media = entry.get("media_thumbnail", []) or entry.get("media_content", []) or []
                    if media:
                        image_url = media[0].get("url", "")
                collected.append({
                    "source": source["name"], "category": source["category"],
                    "title": title, "summary": summary, "url": url,
                    "image_url": image_url,
                    "published": published or datetime.min.replace(tzinfo=timezone.utc),
                })
        except Exception:
            logging.exception("Could not process source %s", source["name"])
    collected.sort(key=lambda item: item["published"], reverse=True)
    return collected


def queue_new_items(items):
    with sqlite3.connect(DB_PATH) as conn:
        recent_titles = [row[0] for row in conn.execute(
            "SELECT title FROM seen WHERE seen_at >= ?",
            ((datetime.now(timezone.utc) - timedelta(hours=MAX_AGE_HOURS)).isoformat(),)
        ).fetchall()]
        for item in items:
            existing = conn.execute("SELECT 1 FROM seen WHERE url=?", (item["url"],)).fetchone()
            if existing:
                continue
            if is_duplicate_title(item["title"], recent_titles):
                logging.info("Skipped near-duplicate headline: %s", item["title"])
                conn.execute(
                    "INSERT OR IGNORE INTO seen(url,title,source,seen_at) VALUES (?,?,?,?)",
                    (item["url"], item["title"], item["source"], datetime.now(timezone.utc).isoformat()),
                )
                continue
            urgent = bool(URGENT_RE.search(item["title"]))
            seen_at = datetime.now(timezone.utc).isoformat()
            conn.execute(
                "INSERT OR IGNORE INTO seen(url,title,source,seen_at) VALUES (?,?,?,?)",
                (item["url"], item["title"], item["source"], seen_at),
            )
            conn.execute(
                """INSERT OR IGNORE INTO pending
                (url,title,summary,source,category,published,urgent,queued_at,image_url)
                VALUES (?,?,?,?,?,?,?,?,?)""",
                (item["url"], item["title"], item["summary"], item["source"],
                 item["category"], item["published"].isoformat(), int(urgent),
                 seen_at, item.get("image_url", "")),
            )
            recent_titles.append(item["title"])
        conn.commit()


def pending_items(urgent=None):
    query = "SELECT url,title,summary,source,category,published,urgent,image_url FROM pending"
    args = ()
    if urgent is not None:
        query += " WHERE urgent=?"
        args = (int(urgent),)
    query += " ORDER BY urgent DESC, published DESC"
    with sqlite3.connect(DB_PATH) as conn:
        rows = conn.execute(query, args).fetchall()
    return [
        {"url":r[0],"title":r[1],"summary":r[2],"source":r[3],"category":r[4],
         "published":r[5],"urgent":bool(r[6]),"image_url":r[7]} for r in rows
    ]


def mark_published(url):
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("DELETE FROM pending WHERE url=?", (url,))
        conn.commit()


def publish_urgent():
    urgent_items = pending_items(urgent=True)
    posted = 0
    for item in urgent_items[:MAX_URGENT_PER_RUN]:
        try:
            send_to_telegram(format_post(item, urgent=True), item.get("image_url", ""))
            mark_published(item["url"])
            posted += 1
            logging.info("Published urgent item: %s", item["title"])
        except Exception:
            logging.exception("Urgent publication failed: %s", item["title"])
    return posted


def due_scheduled_slot(now):
    """
    Return the most recent planned Moscow-time slot if this run is no more
    than 20 minutes late. The 10-minute polling schedule acts as a fallback
    when GitHub delays or misses a dedicated hourly cron event.
    """
    planned = []
    if 6 <= now.hour <= 23:
        planned.append(now.replace(minute=0, second=0, microsecond=0))
    if now.hour in {8, 12, 18, 19, 20, 21}:
        planned.append(now.replace(minute=30, second=0, microsecond=0))
    eligible = [
        slot for slot in planned
        if timedelta(0) <= now - slot <= timedelta(minutes=20)
    ]
    return max(eligible) if eligible else None


def publish_scheduled(slot_time):
    slot = slot_time.strftime("%Y-%m-%d-%H-%M")
    if state_get("last_scheduled_slot") == slot:
        logging.info("Scheduled slot %s already published.", slot)
        return
    regular_items = pending_items(urgent=False)
    if not regular_items:
        logging.info("No queued non-urgent story for slot %s; skipping rather than inventing news.", slot)
        return
    item = regular_items[0]
    send_to_telegram(format_post(item, hourly=True), item.get("image_url", ""))
    mark_published(item["url"])
    state_set("last_scheduled_slot", slot)
    logging.info("Published scheduled item for %s: %s", slot, item["title"])


def main():
    if not BOT_TOKEN or not CHANNEL_ID:
        raise RuntimeError("Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHANNEL_ID in GitHub Actions secrets.")

    init_db()
    now_msk = datetime.now(MSK)
    logging.info(
        "Run diagnostics: event cron=%r; UTC=%s; Moscow=%s",
        SCHEDULE_CRON, datetime.now(timezone.utc).isoformat(), now_msk.isoformat()
    )
    sources = json.loads(SOURCES_PATH.read_text(encoding="utf-8"))["sources"]
    items = fetch_new_items(sources)

    with sqlite3.connect(DB_PATH) as conn:
        known_count = conn.execute("SELECT COUNT(*) FROM seen").fetchone()[0]

    if known_count == 0:
        # First run only establishes a baseline; it does not post old headlines.
        queue_new_items(items)
        with sqlite3.connect(DB_PATH) as conn:
            conn.execute("DELETE FROM pending")
            conn.commit()
        logging.info("First run baseline saved: %s existing RSS items; no posts sent.", len(items))
        return

    queue_new_items(items)
    logging.info("Collected %s new RSS items; %s waiting in queue.",
                 len(items), len(pending_items()))

    urgent_count = publish_urgent()
    logging.info("Urgent posts sent this run: %s", urgent_count)

    # UTC cron slots converted to Moscow time (UTC+3):
    # Every hour 06:00–23:00 MSK, plus second posts at 08:30,
    # 12:30, 18:30, 19:30, 20:30 and 21:30 MSK.
    scheduled_crons = {"0 3-20 * * *", "30 5,9,15-18 * * *", "*/10 * * * *"}
    if SCHEDULE_CRON in scheduled_crons:
        due_slot = due_scheduled_slot(datetime.now(MSK))
        if due_slot:
            publish_scheduled(due_slot)
        else:
            logging.info("No planned publication slot is due in the current 20-minute recovery window.")


if __name__ == "__main__":
    main()
