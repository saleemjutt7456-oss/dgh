# dgh

Posts the "Daily Vibes Reels Series" automatically: **Facebook Reels, Instagram Reels and YouTube Shorts**.
Nothing is generated here. The videos are made elsewhere (Gemini), saved in Google Drive and listed in a Google Sheet.

| Item | Value |
| --- | --- |
| Drive folder | `Daily Vibes Reels Series` (`1e5Ra_Io3HRmrsYC_PYJRh8Vd3Xv_zDCP`) |
| Sheet | `11-WW2GI1S4K6wrr9raVN-ZEUmaWPL8RMAV7OXbwb0b4`, tab `Reels Queue` |
| Schedule | **08:00** and **19:00** Pakistan time (`0 3 * * *` and `0 14 * * *` UTC; GitHub can start 10 to 40 minutes late) |

## What one run does
1. Finds the first row of `Reels Queue` whose `Status` is `Generated (Ready to Post)`.
2. Finds its `.mp4` in the Drive folder (see "Matching the video" below).
3. Sends it out:
   - **`MAKE_WEBHOOK_URL` secret set:** a JSON message goes to your Make.com webhook with `video_url`,
     `drive_file_id`, `caption` (Viral Caption), `hashtags`, `full_text` (caption + hashtags),
     `trending_audio`, `platforms` and `file_name`. Your Make scenario then posts to Facebook, Instagram and YouTube.
   - **No webhook:** the script posts directly with the Graph and YouTube APIs, using the Meta and YouTube secrets below.
4. Sets `Status` to `Posted (2026-11-29 08:05 PKT)`. While posting the cell says `Posting`, so a row can never
   be posted twice. If sending fails, the Status goes back to `Generated (Ready to Post)` and the next run tries again.

One row per run, so one Reel in the morning and one in the evening.

## Matching the video
The script needs to know which Drive file belongs to a row. It uses, in this order: a `Drive File ID` / `Drive Video URL`
column, a `File Name` (or `Video File Name`) column, or a file name that appears anywhere in the row. Add a `File Name`
column with the exact `.mp4` name if your sheet has none. The first run logs the sheet's columns and the folder's files.

## Setup
1. **Service account.** https://console.cloud.google.com > a project > enable **Google Sheets API** and
   **Google Drive API** > IAM & Admin > Service Accounts > create one > Keys > Add key > JSON. Copy its email.
2. **Share with the service account email:** the Drive folder as **Viewer** and the Sheet as **Editor**.
3. **GitHub secrets** (repo > Settings > Secrets and variables > Actions > New repository secret):

| Secret | Value |
| --- | --- |
| `GOOGLE_SERVICE_ACCOUNT_JSON` | the whole contents of the downloaded JSON file |
| `MAKE_WEBHOOK_URL` | the URL of a Make.com "Custom webhook" (webhook mode) |

   Direct mode (no Make) needs these instead: `FB_PAGE_ID`, `FB_PAGE_TOKEN`, `IG_USER_ID` (Instagram Reels),
   `YT_CLIENT_ID`, `YT_CLIENT_SECRET`, `YT_REFRESH_TOKEN` (YouTube Shorts). A platform whose secrets are missing is skipped.
4. **Test:** Actions > Daily Vibes Reels > Run workflow with `dry_run` = `1`: it shows the next row and its video
   and posts nothing. Then run it with `0`.

## Make.com notes
- `video_url` is a Google Drive download link. It only opens for Make if the file or folder is shared
  "Anyone with the link: Viewer". Without that, use a Make **Google Drive > Download a file** module with `drive_file_id`.
- The webhook answers "Accepted" at once, so the script cannot know whether Make later fails to post; check the
  scenario's history in Make.
- `trending_audio` is only a suggestion for you: Facebook, Instagram and YouTube APIs cannot add their trending music.
  Direct mode ignores it.

## Files
`main.py` (the poster), `facebook.py`, `instagram.py`, `youtube.py` (direct posting), `.github/workflows/daily_reels.yml`.
