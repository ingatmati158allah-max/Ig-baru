import json
     import re
     import sys
     import urllib.request

     UA = (
         "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
         "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
     )


     def fetch(url):
         req = urllib.request.Request(url, headers={"User-Agent": UA})
         return urllib.request.urlopen(req, timeout=60).read()


     def main():
         url = sys.argv[1]
         m = re.search(r"instagram\.com/(p|reel)/([A-Za-z0-9_-]+)", url)
         if not m:
             sys.exit("URL Instagram tidak valid")
         kind, code = m.group(1), m.group(2)

         html = fetch(f"https://www.instagram.com/{kind}/{code}/embed/").decode(
             "utf-8", "ignore"
         )
         media = None
         for mm in re.finditer(r'"contextJSON"\s*:\s*("(?:[^"\\]|\\[\s\S])*")', html):
             try:
                 data = json.loads(json.loads(mm.group(1)))
                 md = data.get("gql_data", {}).get("shortcode_media")
                 if md and md.get("shortcode") == code:
                     media = md
                     break
             except Exception:
                 continue
         if not media:
             sys.exit("media tidak ditemukan (post privat?)")

         items = [media]
         sidecar = media.get("edge_sidecar_to_children") or {}
         edges = sidecar.get("edges") or []
         if edges:
             items = [e.get("node") for e in edges if e.get("node")]

         video_url = None
         for it in items:
             if it.get("is_video") and it.get("video_url"):
                 video_url = it["video_url"]
                 break
         if not video_url:
             sys.exit("bukan video / tidak ada video_url")

         data = fetch(video_url)
         with open("video.mp4", "wb") as f:
             f.write(data)
         print(f"OK {len(data)} bytes")


     if __name__ == "__main__":
         main()
