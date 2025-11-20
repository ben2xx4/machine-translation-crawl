#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import os, pathlib, textwrap, json

ROOT = pathlib.Path("vi-diacritics")

FILES = {
  "requirements.txt": """\
feedparser
trafilatura
PyYAML
regex
""",
  ".gitignore": """\
__pycache__/
.venv/
venv/
.env
*.pyc
data/raw/*
data/clean/*
!data/**/.gitkeep
""",
  "configs/news_sources.yaml": """\
feeds:
  # VnExpress
  - "https://vnexpress.net/rss/tin-moi-nhat.rss"
  - "https://vnexpress.net/rss/the-gioi.rss"
  - "https://vnexpress.net/rss/kinh-doanh.rss"
  # Tuổi Trẻ
  - "https://tuoitre.vn/rss/tin-moi-nhat.rss"
  - "https://tuoitre.vn/rss/thoi-su.rss"
  # Dân Trí (ví dụ)
  - "https://dantri.com.vn/rss.htm"
max_articles_per_feed: 200
""",
  "data/raw/news/.gitkeep": "",
  "data/clean/news/.gitkeep": "",
  "crawlers/news/news_rss_crawl.py": textwrap.dedent(r"""
    import os, json, uuid, argparse, time, threading
    from datetime import datetime, timedelta, timezone
    from urllib.parse import urlparse
    from concurrent.futures import ThreadPoolExecutor, as_completed

    import feedparser, trafilatura, yaml

    UA = os.getenv("USER_AGENT", "vi-diacritics-news/0.1")
    LOCK = threading.Lock()

    def fetch_article(url: str, timeout=15, retries=2, delay=0.0):
        if delay > 0: time.sleep(delay)
        last_exc = None
        for _ in range(retries + 1):
            try:
                downloaded = trafilatura.fetch_url(url, no_ssl=True, user_agent=UA, timeout=timeout)
                if not downloaded:
                    raise RuntimeError("fetch_url returned None")
                text = trafilatura.extract(downloaded, output="txt", include_links=False, include_formatting=False)
                if text and len(text.split()) >= 80:
                    return text
                last_exc = RuntimeError("extracted too short or None")
            except Exception as e:
                last_exc = e; time.sleep(0.8)
        raise last_exc

    def entry_time(entry):
        for k in ("published_parsed", "updated_parsed"):
            t = getattr(entry, k, None)
            if t:
                try:
                    return datetime(*t[:6], tzinfo=timezone.utc)
                except Exception:
                    pass
        return datetime.now(timezone.utc)

    def main():
        ap = argparse.ArgumentParser()
        ap.add_argument("--cfg", required=True)
        ap.add_argument("--out", required=True)
        ap.add_argument("--workers", type=int, default=16)
        ap.add_argument("--delay", type=float, default=0.2)
        ap.add_argument("--since_days", type=int, default=14)
        ap.add_argument("--max_articles_per_feed", type=int, default=None)
        args = ap.parse_args()

        with open(args.cfg, "r", encoding="utf-8") as f:
            cfg = yaml.safe_load(f)
        max_per_feed = args.max_articles_per_feed or cfg.get("max_articles_per_feed", 100)

        to_fetch = []
        for feed_url in cfg["feeds"]:
            d = feedparser.parse(feed_url)
            for e in d.entries[:max_per_feed]:
                url = e.link
                if not url: continue
                if args.since_days:
                    if entry_time(e) < datetime.now(timezone.utc) - timedelta(days=args.since_days):
                        continue
                to_fetch.append({
                    "url": url,
                    "title": getattr(e, "title", None),
                    "publish_time": getattr(e, "published", None),
                    "domain": urlparse(url).netloc
                })

        os.makedirs(os.path.dirname(args.out), exist_ok=True)
        fetched = 0
        with open(args.out, "w", encoding="utf-8") as fo, ThreadPoolExecutor(max_workers=args.workers) as ex:
            futures = {ex.submit(fetch_article, it["url"], 15, 2, args.delay): it for it in to_fetch}
            for fut in as_completed(futures):
                it = futures[fut]
                try:
                    text = fut.result()
                    rec = {
                        "id": uuid.uuid4().hex,
                        "url": it["url"],
                        "crawl_time": datetime.now().astimezone().isoformat(),
                        "domain": it["domain"],
                        "source_type": "news",
                        "lang": "vi",
                        "doc_id": f"news_{uuid.uuid4().hex[:10]}",
                        "title": it["title"],
                        "publish_time": it["publish_time"],
                        "article_text": text,
                        "robots_cache": "unknown",
                        "license": "unknown"
                    }
                    with LOCK:
                        fo.write(json.dumps(rec, ensure_ascii=False) + "\n")
                        fetched += 1
                except Exception:
                    pass
        print(f"Saved {fetched} articles -> {args.out}")

    if __name__ == "__main__":
        main()
  """),
  "crawlers/news/news_process.py": textwrap.dedent(r"""
    import os, json, argparse, re, unicodedata, uuid
    from datetime import datetime

    PAD = 0
    def strip_vi(s: str) -> str:
        s = s.replace("Đ","D").replace("đ","d")
        s = unicodedata.normalize("NFD", s)
        return "".join(ch for ch in s if unicodedata.category(ch) != "Mn")

    def split_sentences(text: str):
        return [s.strip() for s in re.split(r"(?<=[\.\!\?…])\s+", text) if s.strip()]

    def main():
        ap = argparse.ArgumentParser()
        ap.add_argument("--in", dest="inp", required=True)
        ap.add_argument("--out", required=True)
        ap.add_argument("--min_words", type=int, default=4)
        ap.add_argument("--max_words", type=int, default=128)
        args = ap.parse_args()

        os.makedirs(os.path.dirname(args.out), exist_ok=True)
        n_in, n_out = 0, 0
        with open(args.out, "w", encoding="utf-8") as fo, open(args.inp, "r", encoding="utf-8") as fi:
            for line in fi:
                art = json.loads(line)
                n_in += 1
                for idx, sent in enumerate(split_sentences(art["article_text"])):
                    words = sent.split()
                    if not (args.min_words <= len(words) <= args.max_words): 
                        continue
                    tgt = re.sub(r"\s+"," ", sent)
                    src = strip_vi(tgt)
                    rec = {
                        "id": uuid.uuid4().hex,
                        "url": art["url"],
                        "crawl_time": art["crawl_time"],
                        "domain": art["domain"],
                        "source_type": art["source_type"],
                        "lang": "vi",
                        "doc_id": art["doc_id"],
                        "paragraph_idx": None,
                        "sentence_idx": idx,
                        "title": art.get("title"),
                        "publish_time": art.get("publish_time"),
                        "text_tgt": tgt,
                        "text_src": src,
                        "len_words": len(words),
                        "len_chars": len(tgt),
                        "quality_flags": []
                    }
                    fo.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    n_out += 1
        print(f"Processed {n_in} articles -> {n_out} sentences | {args.out}")

    if __name__ == "__main__":
        main()
  """),
}

def write_files():
    for rel, content in FILES.items():
        path = ROOT / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)

if __name__ == "__main__":
    write_files()
    print(f"✅ Scaffold created at: {ROOT.resolve()}")
