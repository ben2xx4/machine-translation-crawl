# -*- coding: utf-8 -*-
import argparse, json, os, time, requests
from typing import List, Dict

API = "https://vi.wikipedia.org/w/api.php"
UA_DEFAULT = os.getenv(
    "WIKI_UA",
    "vi-diacritics-crawler/0.2 (+https://github.com/ben2xx4; contact: youremail@example.com)"
)

def session_with_ua(ua: str) -> requests.Session:
    s = requests.Session()
    s.headers.update({
        "User-Agent": ua,
        "Accept": "application/json",
        "Accept-Language": "vi,en;q=0.8",
    })
    return s

def safe_call(session: requests.Session, params: Dict, retries=6, backoff=0.8):
    last = None
    for k in range(retries):
        try:
            r = session.get(API, params=params, timeout=30)
            # backoff lịch sự khi bị chặn
            if r.status_code in (403, 429, 503):
                time.sleep(backoff * (k + 1))
                continue
            r.raise_for_status()
            data = r.json()
            # MediaWiki báo lỗi trong JSON (HTTP 200)
            if "error" in data:
                code = data["error"].get("code", "")
                if code in ("maxlag", "ratelimited"):
                    time.sleep(backoff * (k + 1))
                    continue
                # lỗi khác -> ném ra để caller xử lý
                raise RuntimeError(f"MW API error: {data['error']}")
            return data
        except Exception as e:
            last = e
            time.sleep(backoff * (k + 1))
    if last: raise last
    raise RuntimeError("request failed")

def list_allpages(session: requests.Session, target_pages: int, sleep: float = 0.25):
    """Yield dicts {pageid,title} using list=allpages with continuation."""
    params = {
        "action": "query",
        "format": "json",
        "utf8": 1,
        "list": "allpages",
        "apnamespace": "0",
        "aplimit": "50",   # đủ an toàn cho client không bot
        "maxlag": "5",
    }
    yielded = 0
    apcontinue = None
    while yielded < target_pages:
        if apcontinue:
            params["apcontinue"] = apcontinue
        data = safe_call(session, params)
        pages = data.get("query", {}).get("allpages", [])
        for p in pages:
            yielded += 1
            yield {"pageid": p.get("pageid"), "title": p.get("title")}
            if yielded >= target_pages:
                break
        apcontinue = data.get("continue", {}).get("apcontinue")
        if not apcontinue:
            break
        time.sleep(sleep)

def fetch_extracts(session: requests.Session, pageids: List[int]) -> List[Dict]:
    """Fetch extracts (plain text) for a batch of pageids."""
    if not pageids: return []
    params = {
        "action": "query",
        "format": "json",
        "utf8": 1,
        "prop": "extracts",
        "explaintext": 1,
        "exlimit": "max",
        "pageids": "|".join(str(x) for x in pageids),
        "maxlag": "5",
        "formatversion": "2",   # trả về list dễ parse hơn
        "redirects": "1",
    }
    data = safe_call(session, params)
    return data.get("query", {}).get("pages", [])

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--pages", type=int, default=15000)
    ap.add_argument("--ua", type=str, default=UA_DEFAULT)
    ap.add_argument("--sleep", type=float, default=0.25)
    ap.add_argument("--batch", type=int, default=25, help="số pageid mỗi lượt lấy extracts")
    ap.add_argument("--min_words", type=int, default=20)
    args = ap.parse_args()

    out_dir = os.path.dirname(args.out)
    if out_dir: os.makedirs(out_dir, exist_ok=True)

    s = session_with_ua(args.ua)

    # 1) gom danh sách pageid/title
    ids, titles = [], {}
    for p in list_allpages(s, args.pages, sleep=args.sleep):
        pid = p["pageid"]
        ids.append(pid)
        titles[pid] = p["title"]

    # 2) lấy extracts theo batch
    kept = 0
    with open(args.out, "w", encoding="utf-8") as fo:
        for i in range(0, len(ids), args.batch):
            chunk = ids[i:i+args.batch]
            try:
                pages = fetch_extracts(s, chunk)
            except Exception:
                # lỗi batch này thì bỏ qua và tiếp tục
                continue
            for pg in pages:
                txt = (pg.get("extract") or "").strip()
                if len(txt.split()) < args.min_words:
                    continue
                pid = pg.get("pageid")
                rec = {
                    "pageid": pid,
                    "title": titles.get(pid, pg.get("title")),
                    "url": f"https://vi.wikipedia.org/?curid={pid}",
                    "extract": txt,
                }
                fo.write(json.dumps(rec, ensure_ascii=False) + "\n")
                kept += 1
            # lịch sự với server
            time.sleep(args.sleep)

    print(f"Saved wiki pages: {kept} -> {args.out}")

if __name__ == "__main__":
    main()
