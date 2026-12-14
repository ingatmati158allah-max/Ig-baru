import json
import re
import shutil
import subprocess
import sys
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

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


def save(url, dest):
    _, raw = fetch(url)
    with open(dest, "wb") as f:
        f.write(raw)
    print(f"OK {dest} {len(raw)} bytes")
    return dest


def ensure_ytdlp():
    if shutil.which("yt-dlp"):
        return True
    print("yt-dlp belum ada, install malas-malasan...")
    try:
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "yt-dlp[default]", "yt-dlp-getpot-wpc"], timeout=300, check=False)
    except Exception as e:
        print("pip install yt-dlp gagal:", str(e)[:160])
        return False
    # Patch encoding nodriver: file cdp/*.py mengandung byte latin-1 (mis. ±) tanpa deklarasi
    # encoding -> SyntaxError di Python 3.12+. Transcode latin-1 -> utf-8 bila gagal decode.
    try:
        import site as _site
        from pathlib import Path as _Path
        _patched = 0
        for _base in (_site.getsitepackages() + [_site.getusersitepackages()]):
            _root = _Path(_base) / "nodriver"
            if not _root.exists():
                continue
            for _f in _root.rglob("*.py"):
                try:
                    _raw = _f.read_bytes()
                    _raw.decode("utf-8")
                except UnicodeDecodeError:
                    _f.write_bytes(_raw.decode("latin-1").encode("utf-8"))
                    _patched += 1
                except Exception:
                    pass
        if _patched:
            print(f"nodriver encoding di-patch: {_patched} file")
    except Exception as e:
        print("patch nodriver gagal:", str(e)[:160])
    return shutil.which("yt-dlp") is not None


def run_ytdlp(args, outfile=None):
    if not ensure_ytdlp():
        print("yt-dlp tidak tersedia di runner")
        return False
    try:
        import os
        extra = []
        if not any(a.startswith('--remote-components') for a in args):
            extra += ["--remote-components", "ejs:npm"]
        if os.path.exists("cookies.txt"):
            extra += ["--cookies", "cookies.txt"]
        r = subprocess.run(["yt-dlp"] + extra + args, capture_output=True, text=True, timeout=600)
    except FileNotFoundError:
        print("yt-dlp tidak tersedia di runner")
        return False
    print("yt-dlp stdout tail:", (r.stdout or "")[-400:])
    print("yt-dlp stderr tail:", (r.stderr or "")[-600:])
    if r.returncode != 0:
        return False
    if outfile:
        import os
        if not (os.path.exists(outfile) and os.path.getsize(outfile) > 0):
            print(f"yt-dlp rc=0 tapi file {outfile} tidak ada")
            return False
    return True


def ig_video_url(url):
    m = re.search(r"instagram\.com/(p|reel)/([A-Za-z0-9_-]+)", url)
    if not m:
        return None
    kind, code = m.group(1), m.group(2)
    for k in (kind, "p" if kind == "reel" else "reel"):
        try:
            _, raw = fetch(f"https://www.instagram.com/{k}/{code}/embed/")
            html = raw.decode("utf-8", "ignore")
            for mm in re.finditer(r'"contextJSON"\s*:\s*("(?:[^"\\]|\\[\s\S])*")', html):
                try:
                    data = json.loads(json.loads(mm.group(1)))
                    md = (data.get("gql_data") or {}).get("shortcode_media") or {}
                    if md.get("shortcode") == code and md.get("is_video") and md.get("video_url"):
                        return md["video_url"]
                except Exception:
                    continue
            og = re.search(r'property="og:video"[^>]*content="([^"]+)"', html)
            if og:
                return og.group(1).replace("&amp;", "&")
        except Exception as e:
            print("embed error:", str(e)[:160])
    return None


def tiktok_nowm(url):
    api = "https://www.tikwm.com/api/?url=" + urllib.parse.quote(url, safe="")
    _, raw = fetch(api)
    data = json.loads(raw.decode("utf-8", "ignore"))
    d = data.get("data") or {}
    return d.get("hdplay") or d.get("play"), d.get("music")



def strip_emoji(text):
    text = re.sub(r"[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def detect_lang(text):
    if re.search(r"[\u3040-\u30ff]", text):
        return "ja"
    if re.search(r"[\u4e00-\u9fff]", text):
        return "zh-CN"
    if re.search(r"[\uac00-\ud7af]", text):
        return "ko"
    if re.search(r"[\u0600-\u06ff]", text):
        return "ar"
    if re.search(r"[\u0400-\u04ff]", text):
        return "ru"
    words = set(re.findall(r"[a-z]+", text.lower()))
    id_words = {"halo", "yang", "dan", "di", "ke", "dari", "untuk", "dengan", "ini", "itu", "saya", "aku", "kamu", "apa", "kabar", "ganteng", "cantik", "terima", "kasih", "tolong", "selamat", "pagi", "malam"}
    en_words = {"hello", "thank", "thanks", "you", "the", "and", "is", "are", "what", "your", "please", "good", "morning"}
    return "id" if len(words & id_words) >= len(words & en_words) else "en"


def chunk_text(text, max_len=150):
    chunks = []
    cur = ""
    for word in text.split():
        if cur and len(cur) + 1 + len(word) > max_len:
            chunks.append(cur)
            cur = word
        else:
            cur = (cur + " " + word).strip()
    if cur:
        chunks.append(cur)
    return chunks


def do_tts(raw_text):
    text = strip_emoji(raw_text)
    if not text:
        sys.exit("teks kosong setelah emoji dibuang")
    if len(text) > 500:
        sys.exit("teks melebihi 500 karakter")
    lang = detect_lang(text)
    chunks = chunk_text(text, 150)
    print(f"tts lang={lang} chars={len(text)} chunks={len(chunks)}")
    def fetch_chunk(ch):
        url = (
            "https://translate.google.com/translate_tts"
            f"?ie=UTF-8&client=tw-ob&tl={lang}&q={urllib.parse.quote(ch)}"
        )
        status, raw = fetch(url)
        print(f"chunk HTTP {status} len={len(raw)}")
        if len(raw) < 500:
            raise RuntimeError("respons TTS tidak valid")
        return raw

    with ThreadPoolExecutor(max_workers=4) as ex:
        parts = list(ex.map(fetch_chunk, chunks))
    with open("audio.mp3", "wb") as f:
        f.write(b"".join(parts))
    print(f"OK audio.mp3 {sum(len(p) for p in parts)} bytes")


def _walk_video_renderers(obj, out):
    if isinstance(obj, dict):
        vr = obj.get("videoRenderer")
        if isinstance(vr, dict):
            out.append(vr)
        for v in obj.values():
            _walk_video_renderers(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _walk_video_renderers(v, out)


def _parse_duration_text(txt):
    parts = str(txt or "").split(":")
    try:
        total = 0
        for part in parts:
            total = total * 60 + int(part)
        return total
    except Exception:
        return 0


def _innertube_search(query):
    body = json.dumps({
        "context": {"client": {"clientName": "WEB", "clientVersion": "2.20250101.00.00", "hl": "en", "gl": "US"}},
        "query": query,
    }).encode()
    req = urllib.request.Request(
        "https://www.youtube.com/youtubei/v1/search?key=AIzaSyAO_FJ2SlqU8Q4STEHLGCilw_Y9_11IcWvY",
        data=body,
        headers={"User-Agent": UA, "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.loads(resp.read().decode("utf-8", "ignore"))
    renderers = []
    _walk_video_renderers(data, renderers)
    results = []
    seen = set()
    for vr in renderers:
        vid = vr.get("videoId")
        if not vid or vid in seen:
            continue
        seen.add(vid)
        title = "".join((r.get("text") or "") for r in (((vr.get("title") or {}).get("runs")) or []))
        owner = ""
        owner_runs = ((vr.get("ownerText") or {}).get("runs")) or []
        if owner_runs:
            owner = owner_runs[0].get("text") or ""
        dur_txt = ((vr.get("lengthText") or {}).get("simpleText")) or ""
        results.append({"id": vid, "title": title, "uploader": owner, "duration": _parse_duration_text(dur_txt)})
        if len(results) >= 5:
            break
    return results


def do_playsearch(query):
    # 1) Innertube (judul + channel + durasi lengkap, tanpa bot-check)
    try:
        results = _innertube_search(query)
        if results:
            with open("results.json", "w", encoding="utf-8") as f:
                json.dump(results, f, ensure_ascii=False)
            print(f"OK results.json (innertube) {len(results)} entries")
            return
    except Exception as e:
        print("innertube search error:", str(e)[:200])
    # 2) fallback yt-dlp flat playlist (channel bisa kosong)
    r = subprocess.run(
        ["yt-dlp", "--dump-json", "--flat-playlist", "--no-warnings", f"ytsearch5:{query}"],
        capture_output=True, text=True, timeout=300,
    )
    results = []
    for line in (r.stdout or "").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            e = json.loads(line)
        except Exception:
            continue
        if e.get("id") and e.get("title"):
            results.append({
                "id": e.get("id"),
                "title": e.get("title"),
                "uploader": e.get("uploader") or e.get("channel") or "",
                "duration": e.get("duration") or 0,
            })
        if len(results) >= 5:
            break
    if not results:
        print("yt-dlp stderr tail:", (r.stderr or "")[-600:])
        sys.exit("hasil pencarian kosong")
    with open("results.json", "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False)
    print(f"OK results.json {len(results)} entries")


def _innertube_player_audio(video_id):
    body = json.dumps({
        "context": {"client": {"clientName": "ANDROID_VR", "clientVersion": "1.65.10",
                               "deviceMake": "Oculus", "deviceModel": "Quest 3",
                               "androidSdkVersion": 32, "platform": "TV", "hl": "en", "gl": "US"}},
        "videoId": video_id,
        "playbackContext": {"contentPlaybackContext": {"vis": 0}},
    }).encode()
    req = urllib.request.Request(
        "https://youtubei.googleapis.com/youtubei/v1/player?key=AIzaSyAO_FJ2SlqU8Q4STEHLGCilw_Y9_11IcWvY",
        data=body, headers={"Content-Type": "application/json", "User-Agent": UA}, method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.loads(resp.read().decode("utf-8", "ignore"))
    fmts = ((data.get("streamingData") or {}).get("adaptiveFormats")) or []
    audios = [f for f in fmts if str(f.get("mimeType", "")).startswith("audio/") and f.get("url")]
    if not audios:
        raise RuntimeError("tidak ada format audio")
    audios.sort(key=lambda f: f.get("bitrate") or 0, reverse=True)
    for pref, ext in (("audio/mp4", "m4a"), ("audio/webm", "webm")):
        for f in audios:
            if str(f.get("mimeType", "")).startswith(pref):
                return f["url"], ext
    return audios[0]["url"], "m4a"


def do_playaudio(url):
    m = re.search(r"[?&]v=([A-Za-z0-9_-]{6,})", url) or re.search(r"youtu\.be/([A-Za-z0-9_-]{6,})", url)
    # 1) jalur cepat Innertube (tanpa yt-dlp/ffmpeg)
    if m:
        try:
            stream_url, ext = _innertube_player_audio(m.group(1))
            status, raw = fetch(stream_url)
            dest = f"audio.{ext}"
            with open(dest, "wb") as fh:
                fh.write(raw)
            print(f"OK {dest} {len(raw)} bytes (innertube)")
            return
        except Exception as e:
            print("innertube playaudio error:", str(e)[:200])
    # 1b) jalur Cobalt API: server cobalt yang mengekstrak dari YouTube,
    # bypass bot-check IP runner (yt-dlp sering ditolak dari datacenter)
    try:
        _body = json.dumps({"url": url, "downloadMode": "audio", "audioFormat": "mp3", "audioBitrate": "128"}).encode()
        _status, _raw = fetch("https://api.cobalt.tools/", data=_body, headers={"Accept": "application/json", "Content-Type": "application/json"}, timeout=60)
        _data = json.loads(_raw.decode("utf-8", "ignore"))
        if _data.get("status") in ("tunnel", "redirect") and _data.get("url"):
            _st2, _raw2 = fetch(_data["url"], timeout=120)
            if _raw2:
                with open("audio.mp3", "wb") as fh:
                    fh.write(_raw2)
                print(f"OK audio.mp3 {len(_raw2)} bytes (cobalt)")
                return
        print("cobalt status:", _data.get("status"), str(_data.get("error"))[:200])
    except Exception as e:
        _extra = ""
        try:
            import urllib.error as _ue
            if isinstance(e, _ue.HTTPError):
                _extra = e.read().decode("utf-8", "ignore")[:300]
        except Exception:
            pass
        print("cobalt playaudio error:", str(e)[:200], _extra)
    # 1c0) probe verbose getpot-wpc: plugin ter-load? PO token diminta? (log saja)
    try:
        if ensure_ytdlp():
            _p = subprocess.run(["yt-dlp", "-v", "--simulate", "--extractor-args", "youtube:player_client=mweb,tv,web_safari", url], capture_output=True, text=True, timeout=300)
            for _line in ((_p.stdout or "") + "\n" + (_p.stderr or "")).splitlines():
                _low = _line.lower()
                if any(k in _low for k in ("pot", "wpc", "generating", "po token")):
                    print("WPCPROBE:", _line[:320])
    except Exception as _e:
        print("WPCPROBE err:", str(_e)[:200])
    try:
        _pi = subprocess.run([sys.executable, "-c", "import yt_dlp_plugins.extractor.getpot_wpc; print('WPC_IMPORT_OK')"], capture_output=True, text=True, timeout=120)
        print("WPCIMPORT rc:", _pi.returncode)
        print("WPCIMPORT out:", (_pi.stdout or "")[:300])
        _errlines = [ln for ln in (_pi.stderr or "").splitlines() if ln.strip()]
        print("WPCIMPORTLAST:", " | ".join(_errlines[-4:])[:900])
        _pv = subprocess.run([sys.executable, "-c", "import yt_dlp; print('YTDLP_VER', yt_dlp.version.__version__)"], capture_output=True, text=True, timeout=60)
        print("WPCIMPORT ver:", (_pv.stdout or "")[:200], (_pv.stderr or "")[:200])
    except Exception as _e2:
        print("WPCIMPORT err2:", str(_e2)[:200])
    # 1c) jalur getpot-wpc: Chrome asli mencetak PO token (guest, tanpa login)
    # client mweb/tv/web_safari dipilih agar alur PO token jalan sebelum LOGIN_REQUIRED
    for _client in ("mweb,tv,web_safari", "mweb"):
        if run_ytdlp(["--extractor-args", f"youtube:player_client={_client}", "-f", "bestaudio[ext=m4a]/bestaudio[ext=webm]/bestaudio", "-o", "audio.m4a", url], "audio.m4a"):
            print("OK audio.m4a (getpot-wpc client=" + _client + ")")
            return
    # 2) fallback yt-dlp unduh audio m4a/webm langsung (tanpa ffmpeg)
    for extra in ([], ["--js-runtimes", "node"], ["--extractor-args", "youtube:player_client=android_vr"], ["--extractor-args", "youtube:player_client=ios"]):
        if run_ytdlp(extra + ["-f", "bestaudio[ext=m4a]/bestaudio[ext=webm]/bestaudio", "-o", "audio.m4a", url], "audio.m4a"):
            return
    sys.exit("gagal mengambil audio")


def main():
    url = sys.argv[1]
    fmt = sys.argv[2] if len(sys.argv) > 2 else "full"
    host = urllib.parse.urlparse(url).hostname or ""
    print(f"kind-host={host} format={fmt} url={url}")

    if fmt == "tts":
        do_tts(url)
        return
    if fmt == "playsearch":
        do_playsearch(url)
        return
    if fmt == "playaudio":
        do_playaudio(url)
        return

    is_tt = "tiktok" in host
    is_yt = "youtube" in host or "youtu.be" in host
    is_fb = "facebook" in host or "fb.watch" in host
    is_cc = "capcut" in host
    is_ig = "instagram" in host

    if fmt == "audio" and (is_tt or is_yt):
        if is_tt:
            try:
                _, music = tiktok_nowm(url)
                if music:
                    save(music, "audio.mp3")
                    return
            except Exception as e:
                print("tikwm music error:", str(e)[:160])
        if run_ytdlp(["-x", "--audio-format", "mp3", "-o", "audio.mp3", url], "audio.mp3"):
            return
        sys.exit("gagal mengambil audio")

    if is_ig:
        v = None
        try:
            v = ig_video_url(url)
        except Exception as e:
            print("ig resolver error:", str(e)[:200])
        if v:
            save(v, "video.mp4")
            return
        if run_ytdlp(["-o", "video.mp4", url], "video.mp4"):
            return
        sys.exit("media IG tidak ditemukan (privat?)")

    if is_tt and fmt == "nowm":
        try:
            play, _ = tiktok_nowm(url)
            if play:
                save(play, "video.mp4")
                return
        except Exception as e:
            print("tikwm error:", str(e)[:160])
        if run_ytdlp(["-o", "video.mp4", url], "video.mp4"):
            return
        sys.exit("gagal mengambil video tiktok tanpa watermark")

    if is_yt:
        for extra in ([], ["--js-runtimes", "node"]):
            if run_ytdlp(extra + [
                "-f", "bv*[ext=mp4][vcodec^=avc1][height<=1080]+ba[ext=m4a]/bv*[height<=1080]+ba/b[ext=mp4]/b",
                "--merge-output-format", "mp4", "-o", "video.mp4", url,
            ], "video.mp4"):
                return
        sys.exit("gagal mengambil video youtube")

    if is_fb:
        if run_ytdlp(["-o", "video.mp4", url], "video.mp4"):
            return
        sys.exit("gagal mengambil video facebook")

    if is_cc:
        if run_ytdlp(["-o", "video.mp4", url], "video.mp4"):
            return
        try:
            _, raw = fetch(url)
            html = raw.decode("utf-8", "ignore")
            mp4s = re.findall(r'https?://[^"\'\\\s<>]+\.mp4[^"\'\\\s<>]*', html)
            mp4s = [x.replace("&amp;", "&") for x in mp4s]
            print("capcut mp4 candidates:", len(mp4s))
            if mp4s:
                save(mp4s[0], "video.mp4")
                return
        except Exception as e:
            print("capcut scrape error:", str(e)[:160])
        sys.exit("gagal mengambil video capcut")

    # fallback umum
    if run_ytdlp(["-o", "video.mp4", url], "video.mp4"):
        return
    sys.exit("platform tidak dikenal / gagal download")


if __name__ == "__main__":
    main()
