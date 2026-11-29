"""Upload a video to YouTube (Shorts) with the YouTube Data API, using OAuth secrets."""
import os
import random
import time

TOKEN_URI = "https://oauth2.googleapis.com/token"
SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]


def service():
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    missing = [k for k in ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN") if not os.environ.get(k)]
    if missing:
        raise RuntimeError("Missing secrets: " + ", ".join(missing))
    creds = Credentials(token=None, refresh_token=os.environ["YT_REFRESH_TOKEN"], token_uri=TOKEN_URI,
                        client_id=os.environ["YT_CLIENT_ID"], client_secret=os.environ["YT_CLIENT_SECRET"],
                        scopes=SCOPES)
    creds.refresh(Request())
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def upload(path, title, description, tags, privacy="private", category="28"):
    """Returns the YouTube video id. Category 28 = Science & Technology."""
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload

    yt = service()
    body = {"snippet": {"title": title[:100], "description": description[:5000], "tags": tags[:25],
                        "categoryId": category},
            "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False}}
    request = yt.videos().insert(part="snippet,status", body=body,
                                 media_body=MediaFileUpload(str(path), chunksize=8 * 1024 * 1024, resumable=True))
    response, attempt = None, 0
    while response is None:
        try:
            _, response = request.next_chunk()
        except HttpError as err:
            if err.resp.status in (500, 502, 503, 504) and attempt < 6:
                attempt += 1
                time.sleep(min(60, 2 ** attempt + random.random()))
            else:
                raise
    return response["id"]
