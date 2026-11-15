---
name: x-follow-back-finder
description: >-
  Use when asked to find X accounts that engage with the owner's posts (likes,
  replies, reposts, quotes) but whom the owner doesn't follow yet.
---
# Find engagers you don't follow yet

Read-only. Never follow, unfollow, like, post, or DM for the owner; they follow people themselves.

1. Load the `x-api-mcp-guide` skill and use the connected X plugin.
2. `get_users_me` to get the owner's id and handle.
3. Pull the owner's recent original posts (default: last 30 days, up to ~50; skip pure reposts).
4. For each post, collect engagers: `get_posts_liking_users`, `get_posts_reposted_by`, quote authors from `get_posts_quoted_posts`, and reply authors via `search_posts_all` with `conversation_id:<post id>`. Paginate; respect rate limits (30 calls/min, 1000/day, 25 results per call) and back off on 429.
5. Fetch the owner's full following (`get_users_me_following`) and followers (`get_users_me_followers`).
6. Drop the owner and anyone they already follow. Rank by total engagements (replies and quotes break ties over likes), then by whether they follow the owner.
7. Report posts scanned and date range, unique engagers, and a ranked list: @handle, display name, https://x.com/<handle>, counts by type, and whether they follow the owner. Note any data gaps. Never invent data.
8. After the first report, offer a weekly routine that reruns this.
