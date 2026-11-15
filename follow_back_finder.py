#!/usr/bin/env python3
"""Follow-Back Finder: find accounts that engaged with your X posts
but that you do not follow yet.

Read-only. Uses the official X API v2 with an app Bearer Token (X_BEARER_TOKEN).
Never follows, unfollows, likes, posts, or DMs anyone.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.x.com/2"

# Engagement endpoints are commonly capped near 30 calls/min on paid tiers.
DEFAULT_DELAY = 2.0
DEFAULT_PAGE_SIZE = 25
MAX_RETRIES = 5


class ApiError(Exception):
    def __init__(self, code, url, body):
        self.code = code
        self.url = url
        super().__init__(f"HTTP {code} on {url}: {body}")


class RateLimited(ApiError):
    pass


def _min_interval(delay, last_call):
    if last_call[0] is None:
        return
    wait = delay - (time.time() - last_call[0])
    if wait > 0:
        time.sleep(wait)


def api_get(path, token, params, delay, last_call, allow_codes=()):
    """GET an X API v2 path. Returns the parsed JSON object.

    allow_codes: HTTP statuses to return as {"_http_error": code, ...}
    instead of raising, so a single missing post does not abort the run.
    """
    url = API + path
    if params:
        url += "?" + urllib.parse.urlencode(params, safe=":")
    req = urllib.request.Request(url, headers={"Authorization": "Bearer " + token})
    display = url.split("?")[0]
    for attempt in range(MAX_RETRIES):
        _min_interval(delay, last_call)
        last_call[0] = time.time()
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as e:
            body = e.read().decode(errors="replace")[:800]
            if e.code == 429 and attempt < MAX_RETRIES - 1:
                reset = e.headers.get("x-rate-limit-reset")
                wait = max(5, int(reset) - int(time.time())) if reset else 60
                wait = min(wait, 900)
                print(f"Rate limited; waiting {wait}s", file=sys.stderr)
                time.sleep(wait)
                continue
            if e.code in allow_codes:
                return {"_http_error": e.code, "_body": body, "_url": display}
            if e.code == 429:
                raise RateLimited(e.code, display, body)
            raise ApiError(e.code, display, body)
    raise ApiError(429, display, "too many retries")


def lookup_user(username, token, delay, last_call):
    handle = username.lstrip("@")
    payload = api_get(
        f"/users/by/username/{urllib.parse.quote(handle)}",
        token,
        {"user.fields": "public_metrics,name,username"},
        delay,
        last_call,
    )
    if "data" not in payload:
        sys.exit(f"User not found: {payload}")
    return payload["data"]


def paginate(path, token, params, delay, last_call, page_size, gaps, label, max_results_key="max_results"):
    """Yield item lists from a paginated X API endpoint."""
    page = None
    while True:
        q = dict(params)
        q[max_results_key] = str(page_size)
        if page:
            q["pagination_token"] = page
        try:
            payload = api_get(path, token, q, delay, last_call, allow_codes=(400, 403, 404))
        except ApiError as e:
            gaps.append(f"{label}: {e}")
            return
        if payload.get("_http_error"):
            gaps.append(f"{label}: HTTP {payload['_http_error']} on {payload.get('_url')}")
            return
        yield payload
        page = payload.get("meta", {}).get("next_token")
        if not page:
            return


def fetch_user_list(uid, kind, token, delay, last_call, gaps):
    """Fetch a full followers or following list (up to 1000 per page)."""
    out = {}
    params = {"user.fields": "username,name"}
    for payload in paginate(
        f"/users/{uid}/{kind}",
        token,
        params,
        delay,
        last_call,
        page_size=1000,
        gaps=gaps,
        label=kind,
    ):
        for user in payload.get("data") or []:
            out[user["id"]] = {"username": user.get("username", ""), "name": user.get("name", "")}
    return out


def fetch_posts(uid, start_time, max_posts, token, delay, last_call, gaps):
    """Return original posts since start_time, newest first, skipping retweets."""
    posts = []
    params = {
        "exclude": "retweets",
        "start_time": start_time,
        "tweet.fields": "created_at,conversation_id,referenced_tweets",
    }
    for payload in paginate(
        f"/users/{uid}/tweets",
        token,
        params,
        delay,
        last_call,
        page_size=min(100, max(5, max_posts)),
        gaps=gaps,
        label="user tweets",
    ):
        for tweet in payload.get("data") or []:
            refs = tweet.get("referenced_tweets") or []
            if any(r.get("type") == "retweeted" for r in refs):
                continue
            posts.append(tweet)
            if len(posts) >= max_posts:
                return posts
    return posts


def users_from_payload(payload):
    """Map user id -> {id, username, name} from data and includes."""
    users = {}
    for user in payload.get("includes", {}).get("users") or []:
        users[user["id"]] = user
    # liking_users / retweeted_by put users in data directly
    for item in payload.get("data") or []:
        if "username" in item and "id" in item and "text" not in item:
            users[item["id"]] = item
    return users


def add_engagement(engagers, user, kind, owner_id):
    if not user or "id" not in user:
        return
    uid = user["id"]
    if uid == owner_id:
        return
    rec = engagers.get(uid)
    if rec is None:
        rec = {
            "id": uid,
            "username": user.get("username", ""),
            "name": user.get("name", ""),
            "likes": 0,
            "replies": 0,
            "reposts": 0,
            "quotes": 0,
        }
        engagers[uid] = rec
    else:
        if user.get("username"):
            rec["username"] = user["username"]
        if user.get("name"):
            rec["name"] = user["name"]
    rec[kind] += 1


def collect_user_endpoint(path, kind, post_id, engagers, owner_id, token, delay, last_call, page_size, gaps):
    params = {"user.fields": "username,name"}
    for payload in paginate(
        path,
        token,
        params,
        delay,
        last_call,
        page_size=page_size,
        gaps=gaps,
        label=f"{kind} on {post_id}",
    ):
        for user in (payload.get("data") or []):
            add_engagement(engagers, user, kind, owner_id)


def collect_quote_authors(post_id, engagers, owner_id, token, delay, last_call, page_size, gaps):
    params = {
        "tweet.fields": "author_id",
        "expansions": "author_id",
        "user.fields": "username,name",
    }
    for payload in paginate(
        f"/tweets/{post_id}/quote_tweets",
        token,
        params,
        delay,
        last_call,
        page_size=max(10, page_size),  # quote_tweets min is 10
        gaps=gaps,
        label=f"quotes on {post_id}",
    ):
        users = users_from_payload(payload)
        for tweet in payload.get("data") or []:
            author = users.get(tweet.get("author_id")) or {"id": tweet.get("author_id")}
            add_engagement(engagers, author, "quotes", owner_id)


def collect_replies(post, owner, start_time, engagers, token, delay, last_call, page_size, gaps, search_state):
    """Collect reply authors for one conversation.

    Prefer search/all (full lookback). If the app cannot use it, fall back to
    search/recent (last 7 days) once and keep using that for the rest of the run.
    """
    post_id = post["id"]
    query = f"conversation_id:{post_id} -from:{owner['username']}"
    params = {
        "query": query,
        "start_time": start_time,
        "tweet.fields": "author_id,created_at",
        "expansions": "author_id",
        "user.fields": "username,name",
    }

    endpoints = search_state.get("endpoints")
    if not endpoints:
        endpoints = ["/tweets/search/all", "/tweets/search/recent"]

    used = None
    payloads = []
    last_error = None
    for path in endpoints:
        try:
            # Probe the first page; 400/401/403 means try the fallback.
            allow = (400, 403, 404) if path.endswith("/all") else ()
            first_params = dict(params)
            first_params["max_results"] = str(max(10, min(page_size, 100)))
            first = api_get(path, token, first_params, delay, last_call, allow_codes=allow)
            if first.get("_http_error"):
                last_error = f"{path}: HTTP {first['_http_error']}"
                continue
            used = path
            payloads.append(first)
            break
        except ApiError as e:
            last_error = str(e)
            if path.endswith("/all"):
                continue
            gaps.append(f"replies on {post_id}: {e}")
            return

    if used is None:
        gaps.append(f"replies on {post_id}: no search endpoint available ({last_error})")
        return

    if used.endswith("/recent") and not search_state.get("warned_recent"):
        search_state["warned_recent"] = True
        gaps.append(
            "Tweet search fell back to /2/tweets/search/recent, which only covers "
            "the last 7 days. Replies older than that are missing. Full 30-day "
            "reply coverage needs search/all access."
        )
    search_state["endpoints"] = [used]

    # Continue pagination on the chosen endpoint, starting after the first page.
    def remaining_pages():
        yield from payloads
        page = payloads[0].get("meta", {}).get("next_token")
        while page:
            q = dict(params)
            q["max_results"] = str(max(10, min(page_size, 100)))
            q["next_token"] = page  # search uses next_token, not pagination_token
            try:
                payload = api_get(used, token, q, delay, last_call, allow_codes=(400, 403, 404))
            except ApiError as e:
                gaps.append(f"replies on {post_id}: {e}")
                return
            if payload.get("_http_error"):
                gaps.append(f"replies on {post_id}: HTTP {payload['_http_error']}")
                return
            yield payload
            page = payload.get("meta", {}).get("next_token")

    for payload in remaining_pages():
        users = users_from_payload(payload)
        for tweet in payload.get("data") or []:
            if tweet.get("id") == post_id:
                continue
            author = users.get(tweet.get("author_id")) or {"id": tweet.get("author_id")}
            add_engagement(engagers, author, "replies", owner["id"])


def rank_key(rec):
    total = rec["likes"] + rec["replies"] + rec["reposts"] + rec["quotes"]
    weighted = rec["replies"] + rec["quotes"]
    follows = 1 if rec.get("follows_you") else 0
    return (-total, -weighted, -follows, rec["username"].lower())


def iso_start(days):
    start = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)
    return start.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def write_csv(path, rows):
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    fieldnames = [
        "rank",
        "handle",
        "display_name",
        "profile_url",
        "likes",
        "replies",
        "reposts",
        "quotes",
        "total",
        "follows_you",
    ]
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for i, rec in enumerate(rows, 1):
            total = rec["likes"] + rec["replies"] + rec["reposts"] + rec["quotes"]
            handle = rec["username"]
            writer.writerow(
                {
                    "rank": i,
                    "handle": handle,
                    "display_name": rec["name"],
                    "profile_url": f"https://x.com/{handle}" if handle else "",
                    "likes": rec["likes"],
                    "replies": rec["replies"],
                    "reposts": rec["reposts"],
                    "quotes": rec["quotes"],
                    "total": total,
                    "follows_you": "yes" if rec.get("follows_you") else "no",
                }
            )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("username", help="X username to scan (with or without @)")
    parser.add_argument("--days", type=int, default=30, help="how far back to look (default 30)")
    parser.add_argument("--max-posts", type=int, default=50, help="max original posts to scan (default 50)")
    parser.add_argument(
        "--output",
        default=None,
        help="CSV path (default: outputs/follow-back-finder-YYYY-MM-DD.csv)",
    )
    parser.add_argument(
        "--page-size",
        type=int,
        default=DEFAULT_PAGE_SIZE,
        help="results per engagement API page (default 25)",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=DEFAULT_DELAY,
        help="minimum seconds between API calls (default 2.0)",
    )
    args = parser.parse_args()
    if args.days < 1 or args.max_posts < 1:
        sys.exit("--days and --max-posts must be >= 1")
    if not 5 <= args.page_size <= 100:
        sys.exit("--page-size must be between 5 and 100")

    token = os.environ.get("X_BEARER_TOKEN")
    if not token:
        sys.exit("Set X_BEARER_TOKEN to your X API v2 app Bearer Token")

    delay = args.delay
    last_call = [None]
    gaps = []
    start_time = iso_start(args.days)

    owner = lookup_user(args.username, token, delay, last_call)
    owner_id = owner["id"]
    print(f"Scanning @{owner['username']} ({owner_id}) from {start_time} to now, "
          f"up to {args.max_posts} posts.", file=sys.stderr)

    posts = fetch_posts(owner_id, start_time, args.max_posts, token, delay, last_call, gaps)
    if posts:
        dates = sorted(p.get("created_at") or "" for p in posts)
        date_range = f"{dates[0]} to {dates[-1]}"
    else:
        date_range = f"{start_time} to now (no posts found)"
    print(f"Collected {len(posts)} original posts ({date_range}).", file=sys.stderr)

    engagers = {}
    search_state = {}
    for i, post in enumerate(posts, 1):
        post_id = post["id"]
        print(f"[{i}/{len(posts)}] {post_id}", file=sys.stderr)
        collect_user_endpoint(
            f"/tweets/{post_id}/liking_users",
            "likes",
            post_id,
            engagers,
            owner_id,
            token,
            delay,
            last_call,
            args.page_size,
            gaps,
        )
        collect_user_endpoint(
            f"/tweets/{post_id}/retweeted_by",
            "reposts",
            post_id,
            engagers,
            owner_id,
            token,
            delay,
            last_call,
            args.page_size,
            gaps,
        )
        collect_quote_authors(post_id, engagers, owner_id, token, delay, last_call, args.page_size, gaps)
        collect_replies(post, owner, start_time, engagers, token, delay, last_call, args.page_size, gaps, search_state)

    print("Fetching following and followers lists...", file=sys.stderr)
    following = fetch_user_list(owner_id, "following", token, delay, last_call, gaps)
    followers = fetch_user_list(owner_id, "followers", token, delay, last_call, gaps)

    candidates = []
    skipped_already_following = 0
    for uid, rec in engagers.items():
        if uid == owner_id:
            continue
        if uid in following:
            skipped_already_following += 1
            continue
        rec["follows_you"] = uid in followers
        candidates.append(rec)
    candidates.sort(key=rank_key)

    today = dt.date.today().isoformat()
    output = args.output or os.path.join("outputs", f"follow-back-finder-{today}.csv")
    write_csv(output, candidates)

    print()
    print(f"Posts scanned: {len(posts)}")
    print(f"Date range: {date_range}")
    print(f"Unique engagers (before removing accounts you already follow): {len(engagers)}")
    print(f"Already following (removed): {skipped_already_following}")
    print(f"Accounts you don't follow yet: {len(candidates)}")
    print(f"CSV: {output}")
    if gaps:
        print()
        print("Data gaps / warnings:")
        # Deduplicate identical messages while keeping order.
        seen = set()
        for gap in gaps:
            if gap in seen:
                continue
            seen.add(gap)
            print(f"  - {gap}")
    else:
        print("No data gaps reported.")

    if candidates:
        print()
        print(f"{'rank':<5} {'handle':<20} {'likes':>6} {'replies':>7} {'reposts':>8} "
              f"{'quotes':>7} {'total':>6}  follows_you  profile")
        for i, rec in enumerate(candidates, 1):
            total = rec["likes"] + rec["replies"] + rec["reposts"] + rec["quotes"]
            handle = rec["username"]
            print(
                f"{i:<5} @{handle:<19} {rec['likes']:6d} {rec['replies']:7d} "
                f"{rec['reposts']:8d} {rec['quotes']:7d} {total:6d}  "
                f"{'yes' if rec['follows_you'] else 'no':<12} https://x.com/{handle}"
            )


if __name__ == "__main__":
    main()
