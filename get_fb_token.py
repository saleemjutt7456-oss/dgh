#!/usr/bin/env python3
"""Run ONCE on your own computer to get a Facebook Page ID and a long-lived Page token.

  pip install requests
  python get_fb_token.py APP_ID APP_SECRET SHORT_USER_TOKEN

SHORT_USER_TOKEN comes from https://developers.facebook.com/tools/explorer/ (select your app,
add permissions pages_show_list, pages_read_engagement, pages_manage_posts, then Generate
Access Token). A Page token created from a long-lived user token does not expire.
"""
import sys

import requests

if len(sys.argv) != 4:
    sys.exit(__doc__)
app_id, app_secret, short = sys.argv[1:]
G = "https://graph.facebook.com"

r = requests.get(f"{G}/oauth/access_token", params={
    "grant_type": "fb_exchange_token", "client_id": app_id,
    "client_secret": app_secret, "fb_exchange_token": short}, timeout=30).json()
if "access_token" not in r:
    sys.exit(f"Could not extend token: {r}")
pages = requests.get(f"{G}/me/accounts", params={"access_token": r["access_token"]}, timeout=30).json()
if not pages.get("data"):
    sys.exit(f"No Pages found for this account: {pages}")
print("\nAdd these as GitHub repository secrets:\n")
for page in pages["data"]:
    print(f"Page: {page['name']}")
    print("  FB_PAGE_ID    =", page["id"])
    print("  FB_PAGE_TOKEN =", page["access_token"], "\n")
