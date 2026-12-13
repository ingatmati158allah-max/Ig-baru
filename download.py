import json
import re
import subprocess
import sys
import urllib.parse
import urllib.request

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)


def fetch(url, data=None, headers=None, timeout=60):
    h = {"User-Agent": UA}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, data=data, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read()


def media_from_embed(html, code):
    for mm in re.finditer(r'"contextJSON"\s*:\s*("(?:[^"\\]|\\[\s\S])*")', html):
        try:
            data = json.loads(json.loads(mm.group(1)))
            md = (data.get("gql_data") or {}).get("shortcode_media")
            if md and md.get("shortcode") == code:
                return md
        except Exception:
            continue
    return None


def video_from_media(media):
    items = [media]
    edges = ((media.get("edge_sidecar_to_children") or {}).get("edges")) or []
    if edges:
        items = [e.get("node") for e in edges if e.get("node")]
    for it in items:
        if it.get("is_video") and it.get("video_url"):
            return it["video_url"]
    return None


def try_embed(kind, code):
    url = f"https://www.instagram.com/{kind}/{code}/embed/"
    status, raw = fetch(url)
    html = raw.decode("utf-8", "ignore")
    print(f"embed {kind}/{code}: HTTP {status} len={len(html)} "
          f"contextJSON={'contextJSON' in html} ogvideo={'og:video' in html}")
    media = media_from_embed(html, code)
    if media:
        v = video_from_media(media)
        if v:
            return v
    m = re.search(r'property="og:video"[^>]*content="([^"]+)"', html)
    if m:
        return m.group(1).replace("&amp;", "&")
    return None


def try_graphql(code):
    body = urllib.parse.urlencode({
        "av": "0", "__d": "www", "__user": "0", "__a": "1", "__req": "3",
        "dpr": "3", "__ccg": "UNKNOWN", "__rev": "1008824440",
        "fb_api_caller_class": "RelayModern",
        "fb_api_req_friendly_name": "PolarisPostActionLoadPostQueryQuery",
        "variables": json.dumps({
            "shortcode": code,
            "fetch_comment_count": "null",
            "fetch_related_profile_media_count": "null",
            "parent_comment_count": "null",
            "child_comment_count": "null",
            "fetch_like_count": "null",
            "fetch_tagged_user_count": "null",
            "fetch_preview_comment_count": "null",
            "has_threaded_comments": "false",
            "hoisted_comment_id": "null",
            "hoisted_reply_id": "null",
        }),
        "server_timestamps": "true",
        "doc_id": "10015901848480474",
    }).encode()
    headers = {
        "Content-Type": "application/x-www-form-urlencoded",
        "X-FB-Friendly-Name": "PolarisPostActionLoadPostQueryQuery",
        "X-CSRFToken": "RVDUooU5MYsBbS1CNN3CzVAuEP8oHB52",
        "X-IG-App-ID": "1217981644879628",
        "X-FB-LSD": "AVqbxe3J_YA",
        "X-ASBD-ID": "129477",
        "Referer": "https://www.instagram.com/",
    }
    status, raw = fetch("https://www.instagram.com/api/graphql", data=body, headers=headers)
    print(f"graphql: HTTP {status} len={len(raw)}")
    data = json.loads(raw.decode("utf-8", "ignore"))
    media = ((data.get("data") or {}).get("xdt_shortcode_media")) or {}
    if media.get("is_video") and media.get("video_url"):
        return media["video_url"]
    return None


def try_ytdlp(url):
    try:
        r = subprocess.run(
            ["yt-dlp", "-o", "video.mp4", "--merge-output-format", "mp4", url],
            capture_output=True, text=True, timeout=180,
        )
    except FileNotFoundError:
        print("yt-dlp tidak tersedia")
        return False
    print("yt-dlp stdout tail:", (r.stdout or "")[-300:])
    print("yt-dlp stderr tail:", (r.stderr or "")[-500:])
    return r.returncode == 0


def main():
    url = sys.argv[1]
    m = re.search(r"instagram\.com/(p|reel)/([A-Za-z0-9_-]+)", url)
    if not m:
        sys.exit("URL Instagram tidak valid")
    kind, code = m.group(1), m.group(2)

    video_url = None
    for fn in (
        lambda: try_embed(kind, code),
        lambda: try_embed("p" if kind == "reel" else "reel", code),
        lambda: try_graphql(code),
    ):
        try:
            video_url = fn()
        except Exception as e:
            print("resolver error:", str(e)[:200])
            video_url = None
        if video_url:
            break

    if video_url:
        print("video_url host:", urllib.parse.urlparse(video_url).hostname)
        data = fetch(video_url)
        with open("video.mp4", "wb") as f:
            f.write(data)
        print(f"OK {len(data)} bytes")
        return

    if try_ytdlp(url):
        print("OK via yt-dlp")
        return

    sys.exit("media tidak ditemukan (post privat? / semua resolver gagal)")


if __name__ == "__main__":
    main()
