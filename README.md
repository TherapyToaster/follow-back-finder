# Follow-Back Finder

A small, read-only tool (and Grok Bot skill pack) that finds X accounts who
liked, replied to, reposted, or quoted your posts, but whom you do not follow
yet. It ranks them by engagement and writes profile links to a CSV so you can
go follow the ones you want.

**It never follows, unfollows, likes, posts, or DMs anyone.** All API calls are
GET requests. You do the following yourself.

## How it works

1. Looks up your account with the official **X API v2** using an app Bearer Token
   (`X_BEARER_TOKEN`).
2. Pulls your recent original posts (default: last 30 days, up to 50). Pure
   reposts are skipped.
3. For each post, collects engagers from:
   - `GET /2/tweets/:id/liking_users`
   - `GET /2/tweets/:id/retweeted_by`
   - `GET /2/tweets/:id/quote_tweets` (quote authors)
   - reply authors via tweet search (`conversation_id:<post id>`). Prefer
     `/2/tweets/search/all` when your app has access; otherwise fall back to
     `/2/tweets/search/recent` (last 7 days) and note the gap.
4. Fetches your full following and follower lists.
5. Drops you and anyone you already follow.
6. Ranks the rest by total engagements, then by replies+quotes (those break
   ties over likes), then by whether they already follow you.
7. Prints a summary and writes a ranked CSV: handle, display name, profile URL
   (`https://x.com/<handle>`), counts by type, and whether they follow you.

Pagination and HTTP 429 backoffs are built in. The script never invents data;
if an endpoint is unavailable or a post cannot be fully scanned, it reports
the gap and continues.

## Setup

Requires Python 3.8+ and no third-party packages. You need an X developer app
whose access covers user tweets, liking users, retweeted_by, quote tweets,
tweet search, followers, and following. Several of those endpoints are on a
paid X API tier.

```bash
cp .env.example .env    # put your Bearer Token in X_BEARER_TOKEN
set -a; . ./.env; set +a
python3 follow_back_finder.py yourhandle
```

Results go to `outputs/follow-back-finder-YYYY-MM-DD.csv` by default. That
folder and all CSVs are gitignored so engagement data is not committed.

### Options

```bash
python3 follow_back_finder.py yourhandle --days 30 --max-posts 50
python3 follow_back_finder.py yourhandle --output outputs/custom.csv
python3 follow_back_finder.py yourhandle --page-size 25 --delay 2
```

| Flag | Default | Purpose |
|---|---|---|
| `--days` | 30 | How far back to look for posts |
| `--max-posts` | 50 | Max original posts to scan |
| `--output` | `outputs/follow-back-finder-YYYY-MM-DD.csv` | CSV path |
| `--page-size` | 25 | Results per engagement API page |
| `--delay` | 2.0 | Minimum seconds between API calls (stay under ~30 calls/min) |

### Environment variables

| Variable | Purpose |
|---|---|
| `X_BEARER_TOKEN` | X API v2 app Bearer Token (required) |

Do not commit `.env`. The Bearer Token is a secret.

## Rate limits and access

The engagement endpoints are easy to rate-limit: plan on about 30 calls per
minute and a daily cap around 1,000 calls, depending on your API tier. A
30-day run over 50 posts can use several hundred calls (four engager
endpoints per post, plus tweet, following, and follower pagination). If you
hit a 429, the script waits and retries.

Full-archive reply search (`search/all`) may not be available on every plan.
When it is not, replies are only collected for the last 7 days, and the
script says so.

## Grok Bot skills

`skills/` holds the assistant instructions used by the Follow-Back Finder
Grok Bot:

- `skills/follow-back-getting-started/SKILL.md` — first-run setup (handle,
  connected X plugin, lookback window), then the first report and an optional
  weekly routine.
- `skills/x-follow-back-finder/SKILL.md` — the read-only lookup, ranking, and
  reporting method. The bot also never follows, likes, posts, or DMs.

The standalone script follows the same method with a Bearer Token instead of
the X plugin.

## License

MIT, see [LICENSE](LICENSE).
