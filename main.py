#!/usr/bin/env python3
"""Daily Vibes Reels Series: post the next ready Reel from Google Drive / Google Sheets.

Finds the next row of the "Reels Queue" tab whose Status is "Generated (Ready to Post)", finds its .mp4 in the
Drive folder, and sends it out for Facebook Reels, Instagram Reels and YouTube Shorts:
  * MAKE_WEBHOOK_URL set  -> a JSON message goes to your Make.com webhook (video link + caption + hashtags + audio)
  * otherwise, if the Meta / YouTube secrets exist -> the script posts directly with the Graph and YouTube APIs
Then the row's Status becomes "Posted (<time> PKT)". The row is marked "Posting" first so it can never post twice.

Environment
  GOOGLE_SERVICE_ACCOUNT_JSON   service account key (the JSON text)                         required
  MAKE_WEBHOOK_URL              Make.com custom webhook URL                                  webhook mode
  FB_PAGE_ID, FB_PAGE_TOKEN, IG_USER_ID, YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN   direct mode
  POST_MODE                     webhook | direct | auto (default auto: webhook if MAKE_WEBHOOK_URL is set)
  YT_PRIVACY                    public (default) | unlisted | private
  DRY_RUN=1                     show what would be posted, change nothing
  DRIVE_FOLDER_ID, SHEET_ID, SHEET_TAB, READY_STATUS   override the defaults below
"""
import json
import os
import re
import sys
import tempfile
from datetime import datetime, timedelta, timezone

import requests
from google.oauth2.service_account import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload

FOLDER_ID = os.environ.get("DRIVE_FOLDER_ID", "1e5Ra_Io3HRmrsYC_PYJRh8Vd3Xv_zDCP")
SHEET_ID = os.environ.get("SHEET_ID", "11-WW2GI1S4K6wrr9raVN-ZEUmaWPL8RMAV7OXbwb0b4")
SHEET_TAB = os.environ.get("SHEET_TAB", "Reels Queue")
READY = os.environ.get("READY_STATUS", "Generated (Ready to Post)")
SCOPES = ["https://www.googleapis.com/auth/spreadsheets", "https://www.googleapis.com/auth/drive.readonly"]
PKT = timezone(timedelta(hours=5))


def norm(text):
    return re.sub(r"\s+", " ", str(text or "").strip().lower())


# ----------------------------------------------------------------------------- Google
def google_services():
    raw = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    if not raw:
        sys.exit("GOOGLE_SERVICE_ACCOUNT_JSON is not set (add the service account key as a repository secret).")
    try:
        creds = Credentials.from_service_account_info(json.loads(raw), scopes=SCOPES)
    except Exception as err:
        sys.exit(f"GOOGLE_SERVICE_ACCOUNT_JSON is not a valid service account key: {err}")
    print(f"Service account: {creds.service_account_email}")
    return (build("sheets", "v4", credentials=creds, cache_discovery=False),
            build("drive", "v3", credentials=creds, cache_discovery=False))


def col_letter(index):
    letters = ""
    index += 1
    while index:
        index, rem = divmod(index - 1, 26)
        letters = chr(65 + rem) + letters
    return letters


def read_queue(sheets):
    values = sheets.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{SHEET_TAB}'").execute().get("values", [])
    if not values:
        sys.exit(f"The tab '{SHEET_TAB}' is empty.")
    return values[0], values[1:]


def find_col(headers, *wanted, contains=()):
    """Column index by header text: exact (normalised) match first, then 'starts with', then 'contains'."""
    names = [norm(h) for h in headers]
    for w in wanted:
        if norm(w) in names:
            return names.index(norm(w))
    for w in wanted:
        for i, n in enumerate(names):
            if n.startswith(norm(w)):
                return i
    for w in contains:
        for i, n in enumerate(names):
            if w in n:
                return i
    return None


def cell(row, index):
    return row[index].strip() if index is not None and index < len(row) else ""


def put(sheets, row_number, column_index, value):
    sheets.spreadsheets().values().update(
        spreadsheetId=SHEET_ID, range=f"'{SHEET_TAB}'!{col_letter(column_index)}{row_number}",
        valueInputOption="RAW", body={"values": [[value]]}).execute()


def list_videos(drive):
    files, token = [], None
    while True:
        page = drive.files().list(
            q=f"'{FOLDER_ID}' in parents and trashed = false and (mimeType contains 'video/' or name contains '.mp4')",
            fields="nextPageToken, files(id, name, mimeType, size)", pageSize=200, pageToken=token,
            supportsAllDrives=True, includeItemsFromAllDrives=True).execute()
        files += page.get("files", [])
        token = page.get("nextPageToken")
        if not token:
            return files


def match_video(row, headers, videos):
    """The Drive file of this row: by a Drive File ID / URL column, a file-name column, or a file name found in the row."""
    c_id = find_col(headers, "Drive File ID", "File ID", contains=("file id",))
    c_url = find_col(headers, "Drive Video URL", "Drive URL", "Video URL", contains=("drive", "video url", "video link"))
    c_name = find_col(headers, "File Name", "Video File Name", "Video File", "Video Name", contains=("file name", "filename"))
    by_id = {v["id"]: v for v in videos}
    for index in (c_id, c_url):
        match = re.search(r"([\w-]{25,})", cell(row, index)) if index is not None else None
        if match and match.group(1) in by_id:
            return by_id[match.group(1)]
    names = {norm(v["name"]): v for v in videos}
    names.update({norm(os.path.splitext(v["name"])[0]): v for v in videos})
    wanted = norm(cell(row, c_name))
    if wanted and wanted in names:
        return names[wanted]
    blob = norm(" ".join(row))
    hits = [v for v in videos if norm(v["name"]) in blob or norm(os.path.splitext(v["name"])[0]) in blob]
    return max(hits, key=lambda v: len(v["name"])) if hits else None


def download(drive, file_id, dest):
    with open(dest, "wb") as fh:
        dl = MediaIoBaseDownload(fh, drive.files().get_media(fileId=file_id, supportsAllDrives=True),
                                 chunksize=16 * 1024 * 1024)
        done = False
        while not done:
            _, done = dl.next_chunk()
    print(f"  downloaded {os.path.getsize(dest) / 1e6:.1f} MB")


# ----------------------------------------------------------------------------- posting
def send_webhook(url, payload):
    resp = requests.post(url, json=payload, timeout=120)
    if not 200 <= resp.status_code < 300:
        raise RuntimeError(f"Make webhook answered HTTP {resp.status_code}: {resp.text[:200]}")
    print(f"  Make webhook accepted the post (HTTP {resp.status_code}: {resp.text[:60]!r})")


def post_direct(drive, video, text, caption, hashtags):
    """Facebook Reel + Instagram Reel + YouTube Short through the official APIs. Returns {platform: id}."""
    import facebook
    import instagram
    import youtube
    page, token, ig = (os.environ.get(k, "").strip() for k in ("FB_PAGE_ID", "FB_PAGE_TOKEN", "IG_USER_ID"))
    results = {}
    fd, path = tempfile.mkstemp(suffix=".mp4", dir="/tmp")
    os.close(fd)
    try:
        download(drive, video["id"], path)
        if page and token:
            try:
                results["Facebook"] = facebook.post_reel(page, token, path, text)
                print(f"  Facebook Reel published: {results['Facebook']}")
            except Exception as err:
                print(f"  Facebook FAILED: {err}")
        if ig and token:
            try:
                results["Instagram"] = instagram.publish_reel(ig, token, path, text)
                print(f"  Instagram Reel published: {results['Instagram']}")
            except Exception as err:
                print(f"  Instagram FAILED: {err}")
        if os.environ.get("YT_REFRESH_TOKEN"):
            try:
                first = next((ln.strip() for ln in caption.splitlines() if ln.strip()), "Daily Vibes")
                desc = text if "#shorts" in text.lower() else f"{text}\n\n#Shorts"
                tags = [t.lstrip("#") for t in re.findall(r"#\w+", hashtags)][:15] or ["daily vibes"]
                results["YouTube"] = youtube.upload(path, first[:100], desc, tags,
                                                    privacy=os.environ.get("YT_PRIVACY", "").strip() or "public")
                print(f"  YouTube Short uploaded: https://youtu.be/{results['YouTube']}")
            except Exception as err:
                print(f"  YouTube FAILED: {err}")
    finally:
        if os.path.exists(path):
            os.remove(path)
    return results


# ----------------------------------------------------------------------------- main
def main():
    dry = os.environ.get("DRY_RUN") == "1"
    webhook = os.environ.get("MAKE_WEBHOOK_URL", "").strip()
    mode = os.environ.get("POST_MODE", "auto").strip().lower()
    mode = ("webhook" if webhook else "direct") if mode == "auto" else mode
    if mode == "webhook" and not webhook:
        sys.exit("POST_MODE is webhook but MAKE_WEBHOOK_URL is not set.")
    print(f"Mode: {mode}{' (DRY RUN)' if dry else ''}")

    sheets, drive = google_services()
    headers, rows = read_queue(sheets)
    print("Sheet columns:", " | ".join(headers))
    c_status = find_col(headers, "Status")
    if c_status is None:
        sys.exit("The sheet has no 'Status' column.")
    c_cap = find_col(headers, "Viral Caption (Roman Urdu + English)", "Viral Caption", contains=("caption",))
    c_tags = find_col(headers, "Hashtags", contains=("hashtag",))
    c_audio = find_col(headers, "Recommended Trending Audio", contains=("trending audio", "audio"))

    target = next(((n, r) for n, r in enumerate(rows, start=2) if norm(cell(r, c_status)) == norm(READY)), None)
    if not target:
        print(f"No row with Status = '{READY}'. Nothing to post.")
        return 0
    number, row = target
    videos = list_videos(drive)
    print(f"Next row: {number}; {len(videos)} video(s) in the Drive folder")
    video = match_video(row, headers, videos)
    if not video:
        print(f"FAILED: no .mp4 in the Drive folder matches row {number}.")
        print("  Files in the folder:", ", ".join(v["name"] for v in videos[:15]) or "none")
        print("  Add a column 'File Name' (or 'Drive File ID') to the sheet with the video's file name.")
        return 1
    caption, hashtags, audio = cell(row, c_cap), cell(row, c_tags), cell(row, c_audio)
    text = "\n\n".join(x for x in (caption, hashtags) if x)
    print(f"  video: {video['name']} ({video['id']})")
    print(f"  caption: {caption[:80]!r}\n  hashtags: {hashtags[:60]!r}\n  trending audio: {audio[:60]!r}")
    if dry:
        print("Dry run: nothing sent, sheet unchanged.")
        return 0

    put(sheets, number, c_status, "Posting")  # a crash after this can never lead to a double post
    stamp = datetime.now(PKT).strftime("%Y-%m-%d %H:%M PKT")
    try:
        if mode == "webhook":
            send_webhook(webhook, {
                "row": number, "file_name": video["name"], "drive_file_id": video["id"],
                "video_url": f"https://drive.google.com/uc?export=download&id={video['id']}",
                "drive_view_url": f"https://drive.google.com/file/d/{video['id']}/view",
                "caption": caption, "hashtags": hashtags, "full_text": text, "trending_audio": audio,
                "platforms": ["facebook_reels", "instagram_reels", "youtube_shorts"], "sent_at": stamp})
            done = "Make webhook"
        else:
            results = post_direct(drive, video, text, caption, hashtags)
            if not results:
                raise RuntimeError("no platform accepted the video")
            done = ", ".join(results)
    except Exception as err:
        print(f"FAILED: {err}")
        put(sheets, number, c_status, READY)  # nothing was posted: the next run tries again
        return 1
    put(sheets, number, c_status, f"Posted ({stamp})")
    print(f"Status -> Posted ({stamp}) via {done}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
