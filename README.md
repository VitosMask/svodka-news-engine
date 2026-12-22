# сВОДКА — news engine

Telegram news publisher with 24 scheduled editorial slots per day and an urgent-news lane.

## Publishing policy (Moscow time)
- RSS is checked every 10 minutes, 24/7.
- 24 regular publishing slots daily, including weekends:
  - One post every hour from 06:00 through 23:00 MSK.
  - A second post at 08:30, 12:30, 18:30, 19:30, 20:30 and 21:30 MSK.
- No regular posts are sent from 00:00 through 05:59 MSK.
- High-priority headlines matching the urgent keyword rules can be published immediately, including during quiet hours.
- Up to 10 queued urgent stories are attempted per polling run.
- If there is no suitable non-urgent story for a scheduled slot, that slot is skipped. The bot does not invent a story to fill it.

## Editorial voice
Bold, colloquial and concise, but not abusive or misleading. Every post links to the original source. RSS descriptions are treated as source-provided excerpts, not independent verification.

## Important limitations
The urgent classifier in this MVP is keyword-based, not an AI fact-checker. It can miss important stories or flag a headline incorrectly. GitHub Actions scheduled jobs can be delayed, and the current SQLite cache persistence is a lightweight MVP approach rather than a durable database.

## GitHub setup
Repository secrets:
- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_CHANNEL_ID`

The bot must be an administrator of the Telegram channel with permission to post.

## Workflow
- `*/10 * * * *`: poll RSS and publish urgent matches.
- `0 3-20 * * *`: hourly slots, 06:00–23:00 MSK.
- `30 5,9,15-18 * * *`: second posts at 08:30, 12:30, 18:30, 19:30, 20:30 and 21:30 MSK.
- `workflow_dispatch`: manual test run; urgent queue is processed, but no regular scheduled post is forced.

All GitHub Actions cron expressions use UTC; Moscow is UTC+3.
