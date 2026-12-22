# сВОДКА — news engine

Telegram news publisher with an hourly editorial slot and an urgent-news lane.

## Publishing policy (Moscow time)
- RSS is checked every 10 minutes, 24/7.
- One regular story is published on the hourly schedule from 06:00 through 23:00 MSK.
- No regular posts are sent from 00:00 through 05:59 MSK.
- High-priority headlines matching the urgent keyword rules can be published immediately, including during quiet hours.
- Up to 10 queued urgent stories are attempted per polling run.
- If there is no suitable queued story, the hourly slot is skipped. The bot does not invent a story to fill the slot.

## Editorial voice
Bold, colloquial and concise, but not abusive or misleading. Every post links to the original source. RSS descriptions are treated as source-provided excerpts, not independent verification.

## Important limitations
The urgent classifier in this MVP is keyword-based, not an AI editor or fact-checker. It can miss important stories or flag a headline incorrectly. Before enabling broad public distribution, review its behavior and expand source coverage carefully.

## GitHub setup
Repository secrets:
- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_CHANNEL_ID`

The bot must be an administrator of the Telegram channel with permission to post.

## Workflow
- `*/10 * * * *`: poll RSS and publish urgent matches.
- `0 3-20 * * *`: hourly editorial slot, corresponding to 06:00–23:00 Moscow time (UTC+3).
- `workflow_dispatch`: manual test run; urgent queue is processed, but no regular hourly post is forced.

SQLite state is restored and saved through GitHub Actions cache. Cache is a lightweight MVP persistence layer, not a durable database; monitor cache restoration and duplicate behavior.
