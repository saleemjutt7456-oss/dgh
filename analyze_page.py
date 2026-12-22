#!/usr/bin/env python3
"""Read-only analysis of the Facebook Page (and linked Instagram account) with the Page token.
Prints a report: audience, recent posts and Reels with reactions/comments/shares and the insight metrics
the token can read, which content type and topic does best, plus our own posting log. Never prints the token."""
import json
import os
import statistics
import sys
from collections import defaultdict
from pathlib import Path

import requests

G = "https://graph.facebook.com/v21.0"
page, token = os.environ.get("FB_PAGE_ID"), os.environ.get("FB_PAGE_TOKEN")
if not (page and token):
    sys.exit("FB_PAGE_ID / FB_PAGE_TOKEN secrets are missing.")
ROOT = Path(__file__).parent


def get(path, **params):
    params["access_token"] = token
    r = requests.get(f"{G}/{path}", params=params, timeout=40)
    try:
        data = r.json()
    except ValueError:
        return {"error": {"message": f"HTTP {r.status_code}"}}
    return data


def err(d):
    return (d.get("error") or {}).get("message", "")[:140]


def section(title):
    print(f"\n{'=' * 8} {title} {'=' * 8}")


def value_of(ins):
    """First numeric value of an insights response, or None."""
    try:
        v = ins["data"][0]["values"][0]["value"]
        return v if isinstance(v, (int, float)) else sum(v.values()) if isinstance(v, dict) else None
    except (KeyError, IndexError, TypeError):
        return None


# ------------------------------------------------------------------ page
section("PAGE")
info = get(page, fields="name,category,fan_count,followers_count,about,link,verification_status,"
                        "is_published,instagram_business_account{id,username,followers_count,media_count}")
print({k: v for k, v in info.items() if k != "instagram_business_account"} if not info.get("error") else err(info))
ig = info.get("instagram_business_account")

section("PAGE INSIGHTS (last 28 days; metrics Meta still offers)")
metrics = ["page_media_view", "page_total_media_view_unique", "page_views_total", "page_post_engagements",
           "page_daily_follows_unique", "page_follows", "page_video_views", "page_impressions",
           "page_impressions_unique", "page_fan_adds", "page_fan_removes", "page_actions_post_reactions_total"]
for m in metrics:
    d = get(f"{page}/insights", metric=m, period="days_28")
    if d.get("error"):
        print(f"  {m:38s} -", err(d))
    else:
        print(f"  {m:38s} {value_of(d)}")
d = get(f"{page}/insights", metric="page_media_view", period="day", since=int(__import__('time').time()) - 14 * 86400)
if not d.get("error") and d.get("data"):
    print("  page_media_view per day (last 14):", [v.get("value") for v in d["data"][0].get("values", [])])

# ------------------------------------------------------------------ posts
section("RECENT POSTS AND REELS")
posts = get(f"{page}/posts", limit=40, fields=("id,created_time,message,permalink_url,status_type,shares,"
            "reactions.summary(true).limit(0),comments.summary(true).limit(0)")).get("data", [])
reels = get(f"{page}/video_reels", limit=25, fields="id,created_time,description,permalink_url,length,"
            "status").get("data", [])
rows = []
for p in posts:
    rows.append({"id": p["id"], "kind": "photo/post", "when": p["created_time"], "text": (p.get("message") or "")[:70],
                 "reactions": p.get("reactions", {}).get("summary", {}).get("total_count", 0),
                 "comments": p.get("comments", {}).get("summary", {}).get("total_count", 0),
                 "shares": (p.get("shares") or {}).get("count", 0)})
reel_metrics = ["blue_reels_play_count", "post_impressions_unique", "post_video_views", "post_video_avg_time_watched",
                "post_video_view_time", "post_video_social_actions", "fb_reels_total_plays", "fb_reels_replay_count"]
working = {}
for r in reels:
    row = {"id": r["id"], "kind": "reel", "when": r["created_time"], "text": (r.get("description") or "")[:70],
           "length": r.get("length"), "reactions": None, "comments": None, "shares": None}
    for m in reel_metrics:
        if working.get(m) is False:
            continue
        d = get(f"{r['id']}/video_insights", metric=m)
        if d.get("error"):
            if m not in working:
                working[m] = False
                print(f"  reel metric {m}: not available ({err(d)})")
            continue
        working[m] = True
        row[m] = value_of(d)
    rows.append(row)
rows.sort(key=lambda x: x["when"], reverse=True)
for x in rows[:30]:
    extra = {k: v for k, v in x.items() if k in reel_metrics and v is not None}
    print(f"{x['when'][:16]} {x['kind']:10s} react={x['reactions']} com={x['comments']} sh={x['shares']} "
          f"{extra or ''} | {x['text']}")

# ------------------------------------------------------------------ what works
section("WHAT WORKS")
by = defaultdict(list)
for x in rows:
    if x["kind"] != "reel":
        by["photo/post"].append((x["reactions"] or 0) + (x["comments"] or 0) * 3 + (x["shares"] or 0) * 5)
for kind, vals in by.items():
    print(f"  {kind}: {len(vals)} posts, average engagement score {statistics.mean(vals):.1f}, best {max(vals)}")
plays = [x.get("blue_reels_play_count") or x.get("fb_reels_total_plays") or x.get("post_video_views") or 0
         for x in rows if x["kind"] == "reel"]
if plays:
    print(f"  reels: {len(plays)}, plays average {statistics.mean(plays):.1f}, max {max(plays)}, all zero: {not any(plays)}")
top = sorted([x for x in rows if x["kind"] != "reel"],
             key=lambda x: (x['reactions'] or 0) + (x['comments'] or 0) * 3, reverse=True)[:5]
print("  best photo/posts:", [(t["when"][:10], t["text"][:40], t["reactions"], t["comments"]) for t in top])

# ------------------------------------------------------------------ instagram
section("INSTAGRAM")
if ig:
    print({k: ig.get(k) for k in ("username", "followers_count", "media_count")})
    media = get(f"{ig['id']}/media", limit=25, fields="id,timestamp,media_type,media_product_type,like_count,"
                "comments_count,permalink,caption")
    if media.get("error"):
        print("  media:", err(media))

    def ig_insights(mid):
        out = {}
        r = get(f"{mid}/insights", metric="views,reach,saved,shares,total_interactions")
        if r.get("error"):          # some metrics are refused for some media types: ask one by one
            r = {"data": []}
            for met in ("views", "reach", "saved", "shares"):
                x = get(f"{mid}/insights", metric=met)
                if not x.get("error"):
                    r["data"] += x.get("data", [])
        for d in r.get("data", []):
            out[d["name"]] = (d.get("values") or [{}])[0].get("value")
        return out

    rows = []
    for m in media.get("data", []):
        ins = ig_insights(m["id"])
        rows.append((m, ins))
        print(f"  {m['timestamp'][:16]} {m.get('media_product_type')} likes={m.get('like_count')} "
              f"comments={m.get('comments_count')} views={ins.get('views')} reach={ins.get('reach')} "
              f"saved={ins.get('saved')} shares={ins.get('shares')} | {(m.get('caption') or '')[:50]}")
    vs = [(i.get("views") or 0, m) for m, i in rows]
    if vs:
        print(f"  INSTAGRAM SUMMARY (last {len(vs)} posts): total views={sum(v for v, _ in vs)}, "
              f"average={sum(v for v, _ in vs) // len(vs)}, max={max(v for v, _ in vs)}")
        for v, m in sorted(vs, key=lambda x: -x[0])[:3]:
            print(f"    top: {v} views | {m['timestamp'][:10]} | {(m.get('caption') or '')[:50]}")
else:
    print("  no Instagram account linked to this Page")

# ------------------------------------------------------------------ our own log
section("OUR POSTING LOG (uploaded/*.json)")
recs = [json.loads(p.read_text()) for p in sorted((ROOT / "uploaded").glob("*.json"))] if (ROOT / "uploaded").exists() else []
perday = defaultdict(lambda: [0, 0])
for r in recs:
    perday[r["postedAt"][:10]][0 if r["kind"] == "photo" else 1] += 1
print(f"  {len(recs)} records; per day (photos, reels):")
for day in sorted(perday)[-14:]:
    print(f"   {day}: {perday[day]}")
print("  titles:", [r["title"][:30] for r in recs[-8:]])

section("PERMISSIONS THE TOKEN HOLDS")
dbg = requests.get(f"{G}/debug_token", params={"input_token": token, "access_token": token}, timeout=30).json().get("data", {})
print("  ", ", ".join(dbg.get("scopes", [])))
