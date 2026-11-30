#!/usr/bin/env python3
"""Daily Vibes Reels Series: post the next ready Reel from Google Drive / Google Sheets.

Finds the next row of the "Reels Queue" tab whose Status is "Generated (Ready to Post)", finds its .mp4 in the
Drive folder, and posts it directly to Facebook Reels, Instagram Reels and YouTube Shorts with the Graph and
YouTube APIs (no Make.com; a platform whose secrets are missing is skipped).
Then the row's Status becomes "Posted (<time> PKT)". The row is marked "Posting" first so it can never post twice.

Environment
  GOOGLE_SERVICE_ACCOUNT_JSON   service account key (the JSON text)                         required
  FB_PAGE_ID, FB_PAGE_TOKEN, IG_USER_ID, YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN   per platform
  YT_PRIVACY                    public (default) | unlisted | private
  DELETE_AFTER_POST=0           keep the video in Drive after posting (default: moved to Drive trash)
  DRY_RUN=1                     show what would be posted, change nothing
  DRIVE_FOLDER_ID, SHEET_ID, SHEET_TAB, READY_STATUS   override the defaults below
"""
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone

import requests
from google.oauth2.service_account import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload

FOLDER_ID = os.environ.get("DRIVE_FOLDER_ID", "1e5Ra_Io3HRmrsYC_PYJRh8Vd3Xv_zDCP")
MUSIC_FOLDER_ID = os.environ.get("MUSIC_FOLDER_ID", "1DZQAd6SBkQNZGUobO2WQToHRRRm1F2YQ")
SHEET_ID = os.environ.get("SHEET_ID", "11-WW2GI1S4K6wrr9raVN-ZEUmaWPL8RMAV7OXbwb0b4")
SHEET_TAB = os.environ.get("SHEET_TAB", "Reels Queue")
READY = os.environ.get("READY_STATUS", "Generated (Ready to Post)")
SCOPES = ["https://www.googleapis.com/auth/spreadsheets", "https://www.googleapis.com/auth/drive"]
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
    if hits:
        return max(hits, key=lambda v: len(v["name"]))
    # fuzzy: compare the words of the row text (title / concept) with the words of each file name
    def words(t):
        return {w for w in re.split(r"[^a-z0-9]+", t.lower()) if len(w) > 1}
    row_words = words(" ".join(row))
    scored = []
    for v in videos:
        w = words(os.path.splitext(v["name"])[0])
        if w:
            scored.append((len(w & row_words) / len(w), v))
    scored.sort(key=lambda x: -x[0])
    if scored and scored[0][0] >= 0.6 and (len(scored) == 1 or scored[0][0] > scored[1][0]):
        print(f"  matched by similar words: {scored[0][1]['name']} ({scored[0][0]:.0%})")
        return scored[0][1]
    mp4s = [v for v in videos if v["name"].lower().endswith(".mp4")]
    if len(mp4s) == 1:
        print(f"  only one .mp4 in the folder, using it: {mp4s[0]['name']}")
        return mp4s[0]
    return None


def download(drive, file_id, dest):
    with open(dest, "wb") as fh:
        dl = MediaIoBaseDownload(fh, drive.files().get_media(fileId=file_id, supportsAllDrives=True),
                                 chunksize=16 * 1024 * 1024)
        done = False
        while not done:
            _, done = dl.next_chunk()
    print(f"  downloaded {os.path.getsize(dest) / 1e6:.1f} MB")


# ----------------------------------------------------------------------------- background music
AUDIO_EXT = (".mp3", ".m4a", ".aac", ".wav", ".ogg", ".opus", ".flac", ".mp4")


def fetch_music(drive, url, dest):
    """Download the music behind the sheet's Source URL: a Google Drive file or a direct audio link. True if saved."""
    url = (url or "").strip()
    m = re.search(r"drive\.google\.com/(?:file/d/|open\?id=|uc\?(?:[^ ]*&)?id=)([\w-]{20,})", url)
    try:
        if m:
            try:
                download(drive, m.group(1), dest)
                return True
            except Exception:
                url = f"https://drive.google.com/uc?export=download&id={m.group(1)}"
        resp = requests.get(url, stream=True, timeout=60, headers={"User-Agent": "Mozilla/5.0"})
        ctype = resp.headers.get("content-type", "").lower()
        if resp.status_code != 200 or not (ctype.startswith(("audio/", "video/")) or "octet-stream" in ctype
                                           or url.lower().split("?")[0].endswith(AUDIO_EXT)):
            print(f"  music: the link is a web page, not an audio file (HTTP {resp.status_code}, {ctype or 'unknown'})")
            return False
        with open(dest, "wb") as fh:
            for chunk in resp.iter_content(1 << 20):
                fh.write(chunk)
        return os.path.getsize(dest) > 10_000
    except Exception as err:
        print(f"  music: download failed: {err}")
        return False


def list_music(drive):
    try:
        page = drive.files().list(
            q=f"'{MUSIC_FOLDER_ID}' in parents and trashed = false and (mimeType contains 'audio/' or name contains '.mp3' "
              f"or name contains '.m4a' or name contains '.wav' or name contains '.aac' or name contains '.ogg')",
            fields="files(id, name)", pageSize=200, supportsAllDrives=True, includeItemsFromAllDrives=True).execute()
        return page.get("files", [])
    except Exception as err:
        print(f"  music folder: cannot read it ({err})")
        return []


def _probe(path, entry, select):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", select, "-show_entries", entry,
                          "-of", "csv=p=0", path], capture_output=True, text=True).stdout.strip()
    return out


def pick_start(music_path, need):
    """Where in a long track to start: a random point inside its loudest sections (usually where the voice / chorus is),
    skipping the quiet intro and the ending. Returns seconds."""
    try:
        total = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                      music_path], capture_output=True, text=True).stdout.strip())
    except ValueError:
        return 0.0
    if total <= 75:  # a short clip (about 30 s) is used from its very beginning
        return 0.0
    last = total - need - 2
    if last <= 3:
        return 0.0
    first = min(10.0, last / 3)
    levels = []
    res = subprocess.run(["ffmpeg", "-v", "error", "-i", music_path, "-vn", "-af",
                          "aresample=8000,asetnsamples=n=8000:p=0,astats=metadata=1:reset=1,"
                          "ametadata=print:key=lavfi.astats.Overall.RMS_level:file=-", "-f", "null", "-"],
                         capture_output=True, text=True)
    for line in res.stdout.splitlines():
        if "RMS_level=" in line:
            val = line.split("=", 1)[1].strip()
            try:
                levels.append(max(float(val), -90.0))
            except ValueError:
                levels.append(-90.0)
    span = int(need) + 1
    starts = list(range(int(first), int(last) + 1))
    if len(levels) < span + 2 or not starts:
        return round(random.uniform(first, last), 1)
    scored = []
    for st in starts:
        win = levels[st:st + span]
        if len(win) == span:
            scored.append((sum(win) / span, st))
    if not scored:
        return round(random.uniform(first, last), 1)
    scored.sort(reverse=True)
    top = scored[:max(3, len(scored) // 6)]  # loudest sixth of all possible starts
    return float(random.choice(top)[1])


def add_music(video_path, music_path):
    """Mix the music under the video (looped, trimmed, faded out). Returns the new file path or None."""
    try:
        duration = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                         video_path], capture_output=True, text=True).stdout.strip())
    except ValueError:
        return None
    has_voice = bool(_probe(video_path, "stream=codec_type", "a"))
    out = video_path + ".music.mp4"
    fade = f"afade=t=out:st={max(duration - 1.0, 0):.2f}:d=1.0"  # full volume from the first frame, short fade at the end
    loud = "loudnorm=I=-14:TP=-1.5:LRA=11"  # the music is always loud and evenly loud, whatever the video contains
    if has_voice:  # the video's own sound stays audible but quieter than the music
        flt = (f"[1:a]{loud},{fade}[m];[0:a]volume=0.35[v];[v][m]amix=inputs=2:duration=first:normalize=0,"
               f"alimiter=limit=0.95[a]")
    else:
        flt = f"[1:a]{loud},{fade}[a]"
    start = pick_start(music_path, duration)
    print(f"  music starts at {start:.0f}s of the track")
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", video_path, "-stream_loop", "-1", "-ss", f"{start:.2f}", "-i", music_path,
           "-filter_complex", flt, "-map", "0:v:0", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k",
           "-t", f"{duration:.2f}", out]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0 or not os.path.exists(out) or os.path.getsize(out) < 10_000:
        print(f"  music: ffmpeg failed: {res.stderr[-300:]}")
        return None
    return out


# ----------------------------------------------------------------------------- posting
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
        if not shutil.which("ffmpeg"):
            print("  music: ffmpeg is not installed on this runner, posting without music")
        else:
            mfd, mpath = tempfile.mkstemp(suffix=".audio", dir="/tmp")
            os.close(mfd)
            try:
                got = False
                tracks = list_music(drive)
                if tracks:
                    track = random.choice(tracks)
                    print(f"  music: random track '{track['name']}' from the Music folder")
                    download(drive, track["id"], mpath)
                    got = True
                else:
                    print("  music: the Music folder has no audio files yet")
                if got:
                    mixed = add_music(path, mpath)
                    if mixed:
                        os.replace(mixed, path)
                        print("  background music added")
                else:
                    print("  posting the video without added music")
            finally:
                if os.path.exists(mpath):
                    os.remove(mpath)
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
    print("Daily Vibes poster" + (" (DRY RUN)" if dry else ""))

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
        if True:
            results = post_direct(drive, video, text, caption, hashtags)
            if not results:
                raise RuntimeError("no platform accepted the video")
            done = ", ".join(results)
    except Exception as err:
        print(f"FAILED: {err}")
        put(sheets, number, c_status, READY)  # nothing was posted: the next run tries again
        return 1
    put(sheets, number, c_status, f"Posted ({stamp})")
    if os.environ.get("DELETE_AFTER_POST", "1") != "0":
        try:  # moved to the Drive trash (recoverable for 30 days), only after a successful post
            drive.files().update(fileId=video["id"], body={"trashed": True}, supportsAllDrives=True).execute()
            print(f"  video '{video['name']}' moved to the Drive trash")
        except Exception as err:
            print(f"  could not delete the video from Drive (give the service account Editor access to the folder): {err}")
    print(f"Status -> Posted ({stamp}) via {done}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
