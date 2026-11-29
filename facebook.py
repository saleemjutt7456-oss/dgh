"""Post to a Facebook Page through the Graph API (free; your own Page needs no app review)."""
import os

import requests

GRAPH = os.environ.get("FB_GRAPH_URL", "https://graph.facebook.com")  # unversioned = current default


class FacebookError(RuntimeError):
    pass


def _json(resp):
    try:
        data = resp.json()
    except ValueError:
        raise FacebookError(f"HTTP {resp.status_code}: {resp.text[:200]}")
    if resp.status_code >= 400 or "error" in data:
        err = data.get("error", {})
        raise FacebookError(f"{err.get('message', data)} (code {err.get('code')}, "
                            f"subcode {err.get('error_subcode')})")
    return data


def post_photo(page_id, token, image_path, caption):
    """Publish a photo post. Returns the post id."""
    with open(image_path, "rb") as fh:
        data = _json(requests.post(f"{GRAPH}/{page_id}/photos", timeout=180,
                                   data={"caption": caption, "published": "true", "access_token": token},
                                   files={"source": fh}))
    return data.get("post_id") or data["id"]


def post_reel(page_id, token, video_path, description):
    """Publish a Reel (vertical 9:16 mp4, 3-90 s) in the three-step upload flow. Returns video id."""
    start = _json(requests.post(f"{GRAPH}/{page_id}/video_reels", timeout=60,
                                data={"upload_phase": "start", "access_token": token}))
    video_id, upload_url = start["video_id"], start["upload_url"]
    size = os.path.getsize(video_path)
    with open(video_path, "rb") as fh:
        _json(requests.post(upload_url, timeout=600, data=fh,
                            headers={"Authorization": f"OAuth {token}", "offset": "0",
                                     "file_size": str(size)}))
    _json(requests.post(f"{GRAPH}/{page_id}/video_reels", timeout=120,
                        data={"upload_phase": "finish", "video_id": video_id,
                              "video_state": "PUBLISHED", "description": description,
                              "access_token": token}))
    return video_id


def comment(object_id, token, message):
    """Add a comment (used for the story link). Failure is not fatal."""
    try:
        return _json(requests.post(f"{GRAPH}/{object_id}/comments", timeout=60,
                                   data={"message": message, "access_token": token})).get("id")
    except Exception as err:
        print(f"  comment not posted: {err}")
        return None
