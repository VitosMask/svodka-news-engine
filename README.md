# сВОДКА — news engine

Telegram news publisher with 24 scheduled editorial slots per day and an urgent-news lane.

## Publishing policy (Moscow time)
- RSS sources are checked every 10 minutes, 24/7.
- 24 regular publishing slots daily, including weekends:
  - One post every hour from 06:00 through 23:00 MSK.
  - A second post at 08:30, 12:30, 18:30, 19:30, 20:30 and 21:30 MSK.
- No regular posts are sent from 00:00 through 05:59 MSK.
- High-priority headlines matching urgent keyword rules can be published immediately, including during quiet hours.
- If there is no suitable story for a scheduled slot, that slot is skipped.

## Sources
- 16 website/media RSS feeds: TASS, RIA Novosti, Interfax, RBC, Kommersant (main, economy and finance), Vedomosti, Lenta.ru, Izvestia, Gazeta.ru, Rossiyskaya Gazeta, Vesti, Moskovsky Komsomolets, Frank Media and the Bank of Russia.
- 13 Telegram public-channel feeds discovered from the TGStat Russia news/media catalog, routed through RSSHub: RIA Novosti, TASS, RBC News, RT Russian, Mash, Baza, SHOT, Ostorozhno Novosti and Moscow 24.
- TGStat is used as a discovery/catalog source, not as verification of individual claims. RSSHub is a third-party bridge; individual channel routes may be unavailable or rate-limited. Feed failures are logged and skipped.
- Source list is maintained in `config/sources.json`.

## Publication format
- Posts show the outlet/channel name as `Источник:`; no clickable article URL is included in the post text.
- The article URL remains stored internally for deduplication.
- If the feed provides an image enclosure or media thumbnail, the bot tries to publish a photo with caption. If the image is missing or Telegram rejects it, the bot falls back to a text post.
- Keep source attribution visible. Do not remove attribution or imply original reporting.
- RSS descriptions are source-provided excerpts, not independently verified text.

## Important limitations
- The urgent classifier is keyword-based, not an AI fact-checker; a death mention by itself no longer makes a story urgent.
- Similar headlines from different feeds are filtered using normalized title similarity; this reduces repeats but can occasionally suppress two genuinely related stories.
- Feed images and RSSHub availability vary by source; some posts will be text-only.
- This MVP does not yet independently verify claims across multiple outlets or detect semantic duplicates across different URLs.
- GitHub Actions scheduled jobs can be delayed. SQLite cache persistence remains a lightweight MVP approach.

## GitHub setup
Repository secrets:
- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_CHANNEL_ID`

The bot must be an administrator of the Telegram channel with permission to post.

## Workflow
- `*/10 * * * *`: poll all configured feeds and publish urgent matches; this run also recovers a missed regular slot if it is no more than 20 minutes late.
- `0 3-20 * * *`: hourly slots, 06:00–23:00 MSK.
- `30 5,9,15-18 * * *`: second posts at 08:30, 12:30, 18:30, 19:30, 20:30 and 21:30 MSK.
- `workflow_dispatch`: manual test run; urgent queue is processed, but no regular scheduled post is forced.

All GitHub Actions cron expressions use UTC; Moscow is UTC+3.
