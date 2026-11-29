"""Publish a Reel to an Instagram Business/Creator account linked to your Facebook Page.

Uses the Instagram Graph API resumable upload, so the video does not need a public link.
Needs a Page token that includes instagram_basic and instagram_content_publish.
"""
import os
import time

import requests

GRAPH = os.environ.get("FB_GRAPH_URL", "https://graph.facebook.com")


class InstagramError(RuntimeError):
    pass


def _json(resp):
    try:
        data = resp.json()
    except ValueError:
        raise InstagramError(f"HTTP {resp.status_code}: {resp.text[:200]}")
    if resp.status_code >= 400 or "error" in data:
        err = data.get("error", {})
        raise InstagramError(f"{err.get('message', data)} (code {err.get('code')}, subcode {err.get('error_subcode')})")
    return data


def publish_reel(ig_user_id, token, video_path, caption, wait=420):
    """Returns the published media id."""
    made = _json(requests.post(f"{GRAPH}/{ig_user_id}/media", timeout=60, data={
        "media_type": "REELS", "upload_type": "resumable", "caption": caption[:2150],
        "share_to_feed": "true", "access_token": token}))
    container, upload_url = made["id"], made["uri"]
    size = os.path.getsize(video_path)
    with open(video_path, "rb") as fh:
        _json(requests.post(upload_url, data=fh, timeout=600, headers={
            "Authorization": f"OAuth {token}", "offset": "0", "file_size": str(size)}))
    deadline = time.time() + wait
    while True:
        status = _json(requests.get(f"{GRAPH}/{container}", timeout=30,
                                    params={"fields": "status_code,status", "access_token": token}))
        code = status.get("status_code")
        if code == "FINISHED":
            break
        if code in ("ERROR", "EXPIRED"):
            raise InstagramError(f"Instagram could not process the video: {status.get('status')}")
        if time.time() > deadline:
            raise InstagramError("Instagram is still processing the video (timed out)")
        time.sleep(10)
    return _json(requests.post(f"{GRAPH}/{ig_user_id}/media_publish", timeout=60,
                               data={"creation_id": container, "access_token": token}))["id"]
