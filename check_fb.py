#!/usr/bin/env python3
"""Show what the Facebook Page token can do. Never prints the token itself."""
import os
import sys

import requests

G = "https://graph.facebook.com"
page, token = os.environ.get("FB_PAGE_ID"), os.environ.get("FB_PAGE_TOKEN")
if not (page and token):
    sys.exit("FB_PAGE_ID / FB_PAGE_TOKEN secrets are missing.")

info = requests.get(f"{G}/debug_token", params={"input_token": token, "access_token": token}, timeout=30).json()
data = info.get("data", {})
if not data:
    print("debug_token:", info)
else:
    print("token valid        :", data.get("is_valid"))
    print("token type         :", data.get("type"))
    print("app id             :", data.get("app_id"))
    print("expires            :", data.get("expires_at") or "never")
    print("permissions        :", ", ".join(data.get("scopes", [])) or "(none listed)")
    print("granular scopes    :", data.get("granular_scopes"))
    if data.get("error"):
        print("error              :", data["error"])

me = requests.get(f"{G}/{page}", params={"fields": "name,instagram_business_account{id,username}", "access_token": token}, timeout=30).json()
print("page               :", me.get("name"), me.get("error", ""))
ig = me.get("instagram_business_account")
print("instagram linked   :", f"@{ig.get('username')} -> set secret IG_USER_ID = {ig['id']}" if ig else "NO (link a Business/Creator account to this Page)")
need = {"pages_manage_posts", "pages_read_engagement"}
ig_need = {"instagram_basic", "instagram_content_publish"}
print("instagram permissions missing:", ", ".join(sorted(ig_need - set(data.get("scopes", [])))) or "none")
missing = need - set(data.get("scopes", []))
print("\nMISSING permissions:", ", ".join(sorted(missing)) if missing else "none")
