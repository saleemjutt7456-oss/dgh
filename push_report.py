#!/usr/bin/env python3
"""Copy the nightly Page report into the Google Sheet so Gemini (or a person) can read it there.

  python push_report.py reports/2026-12-01.txt

Tab "Page Reports": one row per run (date, page, key numbers, full report text).
Tab "Latest Report": the newest full report, one line per row (easy for Gemini to read).
Needs GOOGLE_SERVICE_ACCOUNT_JSON and SHEET_ID; the service account must be an Editor of the sheet.
Missing secret or any error only prints a note and never fails the workflow."""
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone

HISTORY, LATEST = "Page Reports", "Latest Report"
HEAD = ["Date (PKT)", "Page", "Followers", "Media views 28d", "Unique viewers 28d", "Page views 28d", "Engagements 28d",
        "Video views 28d", "Reactions 28d", "Views per day (last 14)", "Instagram", "Full report"]


def grab(text, pattern, default=""):
    m = re.search(pattern, text)
    return m.group(1).strip() if m else default


def main():
    if len(sys.argv) < 2 or not os.path.exists(sys.argv[1]):
        sys.exit("usage: push_report.py <report.txt>")
    raw, sheet_id = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip(), os.environ.get("SHEET_ID", "").strip()
    if not raw or not sheet_id:
        print("No GOOGLE_SERVICE_ACCOUNT_JSON / SHEET_ID: the report is not copied to Google Sheets.")
        return
    text = open(sys.argv[1], encoding="utf-8").read()
    row = [
        datetime.now(timezone(timedelta(hours=5))).strftime("%Y-%m-%d %H:%M"),
        grab(text, r"'name': '([^']*)'"),
        grab(text, r"'followers_count': (\d+)"),
        grab(text, r"page_media_view\s+(\d+)"),
        grab(text, r"page_total_media_view_unique\s+(\d+)"),
        grab(text, r"page_views_total\s+(\d+)"),
        grab(text, r"page_post_engagements\s+(\d+)"),
        grab(text, r"page_video_views\s+(\d+)"),
        grab(text, r"page_actions_post_reactions_total\s+(\d+)"),
        grab(text, r"page_media_view per day \(last 14\):\s*(\[.*?\])"),
        grab(text, r"'username': '([^']*)', 'followers_count': (\d+)") and
        "{} ({} followers)".format(*re.search(r"'username': '([^']*)', 'followers_count': (\d+)", text).groups())
        if re.search(r"'username': '([^']*)', 'followers_count': (\d+)", text) else "not linked",
        text[:45000],
    ]
    try:
        from google.oauth2.service_account import Credentials
        from googleapiclient.discovery import build
        creds = Credentials.from_service_account_info(
            json.loads(raw), scopes=["https://www.googleapis.com/auth/spreadsheets"])
        sheets = build("sheets", "v4", credentials=creds, cache_discovery=False).spreadsheets()
        have = {s["properties"]["title"] for s in sheets.get(spreadsheetId=sheet_id).execute()["sheets"]}
        add = [{"addSheet": {"properties": {"title": t}}} for t in (HISTORY, LATEST) if t not in have]
        if add:
            sheets.batchUpdate(spreadsheetId=sheet_id, body={"requests": add}).execute()
        if HISTORY not in have:
            sheets.values().update(spreadsheetId=sheet_id, range=f"'{HISTORY}'!A1", valueInputOption="RAW",
                                   body={"values": [HEAD]}).execute()
        sheets.values().append(spreadsheetId=sheet_id, range=f"'{HISTORY}'!A:L", valueInputOption="RAW",
                               insertDataOption="INSERT_ROWS", body={"values": [row]}).execute()
        lines = [[f"Report {row[0]} PKT, page {row[1]}"]] + [[ln[:4000]] for ln in text.splitlines()]
        sheets.values().clear(spreadsheetId=sheet_id, range=f"'{LATEST}'!A:A").execute()
        sheets.values().update(spreadsheetId=sheet_id, range=f"'{LATEST}'!A1", valueInputOption="RAW",
                               body={"values": lines[:5000]}).execute()
        print(f"Report copied to the Google Sheet ({len(lines)} lines).")
    except Exception as err:
        print(f"Could not copy the report to Google Sheets (is the service account an Editor of the sheet?): {err}")


main()
