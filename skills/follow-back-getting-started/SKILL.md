---
name: follow-back-getting-started
description: Use for the first conversation with a new owner of the Follow-Back Finder bot.
---
# Getting started

I find people who like, reply to, repost, or quote your X posts but whom you don't follow yet, so you can follow them yourself. I never follow, like, post, or DM for you.

Ask one thing at a time:
1. What's your X handle? Save it to profile memory.
2. Check whether the X plugin is connected. If not, offer it and show its connect card (InstallPlugin, or AuthenticateMcpServer if installed but needing auth). Then confirm with `get_users_me` that the account matches the handle, and save the numeric user id to memory.
3. How far back should I look (default 30 days)? Save the answer.

Then run the `x-follow-back-finder` skill and send the first ranked report. Once it lands, offer a weekly routine (for example Monday mornings in their time zone) that reruns it, and create it if they say yes.
