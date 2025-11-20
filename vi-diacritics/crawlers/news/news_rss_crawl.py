# -*- coding: utf-8 -*-
import os, json, uuid, argparse, time, threading, requests, re, inspect
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Optional

import feedparser, trafilatura, yaml
from bs4 import BeautifulSoup

DEFAULT_UA = os.getenv(
    "USER_AGENT",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)
LOCK = threading.Lock()

# ---- domain -> list CSS selectors for main content ----
DOMAIN_SELECTORS = {
    "vnexpress.net": ["article.fck_detail", "div.fck_detail", "article"],
    "tuoitre.vn":    ["div.detail-content", "#main-detail-body", "article"],
    "thanhnien.vn":  ["div.abody", "div.detail__content", "article"],
    "vietnamnet.vn": ["div.content-detail", "#ArticleContent", "article"],
    "dantri.com.vn": ["div.dt-news__content", "div.singular-content", "article"],
    "zingnews.vn":   ["div.the-article-body", "article", "div.article-content"],
    "vtv.vn":        ["#divNewsContent", "div#newscontent", "article"],
    "vov.vn":        ["div.article__body", "div#main_detail", "article"],
}

# Các domain hay chặn → ưu tiên lấy body ngay trong RSS (giảm HTTP 428)
PREFER_RSS = {
    "dantri.com.vn", "zingnews.vn", "vtv.vn", "vov.vn", "thanhnien.vn", "vietnamnet.vn"
}

# ------------------------ State helpers ------------------------
def load_state(path: Optional[str]):
    seen = set()
    if path and os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                u = line.strip()
                if u:
                    seen.add(u)
    return seen

def append_state(path: Optional[str], urls):
    if not path or not urls:
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        for u in urls:
            f.write(u + "\n")

# ------------------------ Extract helpers ------------------------
def word_count(txt: Optional[str]) -> int:
    return len(txt.split()) if txt else 0

def html_to_text_basic(html: str) -> str:
    soup = BeautifulSoup(html or "", "html.parser")
    for t in soup(["script", "style", "noscript"]):
        t.decompose()
    text = soup.get_text(" ", strip=True)
    return re.sub(r"\s+", " ", text).strip()

def rss_text_from_entry(entry, min_words: int) -> Optional[str]:
    # Lấy body ngay trong RSS nếu có (summary/content)
    html = None
    if hasattr(entry, "content") and entry.content:
        try:
            html = entry.content[0].value
        except Exception:
            html = None
    if not html:
        html = getattr(entry, "summary", None) or getattr(entry, "description", None)
    if not html:
        return None
    txt = html_to_text_basic(html)
    return txt if word_count(txt) >= min_words else None

def extract_with_selectors(html: str, domain: str) -> Optional[str]:
    sels = DOMAIN_SELECTORS.get(domain, [])
    if not sels:
        return None
    soup = BeautifulSoup(html, "html.parser")
    for t in soup(["script", "style", "noscript"]):
        t.decompose()
    for sel in sels:
        node = soup.select_one(sel)
        if node:
            text = node.get_text(" ", strip=True)
            text = re.sub(r"\s+", " ", text).strip()
            if word_count(text) >= 40:
                return text
    return None

def extract_trafilatura(html: str) -> Optional[str]:
    # Tự dò chữ ký hàm extract để tương thích mọi phiên bản
    try:
        sig = inspect.signature(trafilatura.extract)
        kwargs = {}
        if "output" in sig.parameters:
            kwargs["output"] = "txt"
        if "include_links" in sig.parameters:
            kwargs["include_links"] = False
        if "include_formatting" in sig.parameters:
            kwargs["include_formatting"] = False
        return trafilatura.extract(html, **kwargs)
    except TypeError:
        try:
            return trafilatura.extract(html)
        except Exception:
            return None
    except Exception:
        return None

def extract_text_from_html(html: str, domain: str) -> str:
    # 1) domain-specific selectors (ổn định nhất)
    text = extract_with_selectors(html, domain)
    if text and word_count(text) >= 40:
        return text
    # 2) trafilatura (nếu khả dụng)
    text = extract_trafilatura(html)
    if text and word_count(text) >= 40:
        return text
    # 3) generic BeautifulSoup fallback
    soup = BeautifulSoup(html, "html.parser")
    for t in soup(["script", "style", "noscript"]):
        t.decompose()
    art = soup.find("article")
    text = art.get_text(" ", strip=True) if art else soup.get_text(" ", strip=True)
    return re.sub(r"\s+", " ", text).strip()

def fetch_article(url: str, domain: str, timeout=15, retries=2, delay=0.3, min_words=40, ua=DEFAULT_UA) -> str:
    last_exc = None
    for _ in range(retries + 1):
        try:
            if delay > 0:
                time.sleep(delay)
            r = requests.get(
                url,
                headers={"User-Agent": ua, "Accept-Language": "vi,en;q=0.8"},
                timeout=timeout,
            )
            if not r.ok or not r.text:
                raise RuntimeError("HTTP {}".format(getattr(r, "status_code", "NA")))
            text = extract_text_from_html(r.text, domain)
            if text and word_count(text) >= min_words:
                return text
            last_exc = RuntimeError("extracted too short/None")
        except Exception as e:
            last_exc = e
            time.sleep(0.8)
    raise last_exc or RuntimeError("failed to fetch")

def entry_time(entry):
    for k in ("published_parsed", "updated_parsed"):
        t = getattr(entry, k, None)
        if t:
            try:
                return datetime(*t[:6], tzinfo=timezone.utc)
            except Exception:
                pass
    return datetime.now(timezone.utc)

# ------------------------ Main ------------------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cfg", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--delay", type=float, default=0.5)
    ap.add_argument("--since_days", type=int, default=0)  # 0 = lấy tất cả
    ap.add_argument("--max_articles_per_feed", type=int, default=None)
    ap.add_argument("--min_words", type=int, default=35)
    ap.add_argument("--rss_min_words", type=int, default=15, help="ngưỡng riêng cho body lấy từ RSS")
    ap.add_argument("--ua", type=str, default=DEFAULT_UA)
    ap.add_argument("--print_debug", action="store_true")
    ap.add_argument("--test_url", type=str, default=None)
    ap.add_argument("--state", type=str, default="data/raw/news/seen_urls.txt")
    ap.add_argument("--ignore_state", action="store_true", help="bỏ qua dedup bằng state")
    args = ap.parse_args()

    # Test một URL
    if args.test_url:
        dom = urlparse(args.test_url).netloc
        try:
            r = requests.get(
                args.test_url,
                headers={"User-Agent": args.ua, "Accept-Language": "vi,en;q=0.8"},
                timeout=20
            )
            txt = extract_text_from_html(r.text, dom)
            print("[OK] words:", word_count(txt))
            print(txt[:800], "...")
        except Exception as e:
            print("[ERR]", repr(e))
        return

    with open(args.cfg, "r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    max_per_feed = args.max_articles_per_feed or cfg.get("max_articles_per_feed", 100)

    seen = set() if args.ignore_state else load_state(args.state)
    to_fetch = []
    feed_total = entry_total = 0

    for feed_url in cfg["feeds"]:
        d = feedparser.parse(feed_url)
        feed_total += 1
        entries = d.entries[:max_per_feed]
        entry_total += len(entries)
        for e in entries:
            url = getattr(e, "link", None)
            if not url:
                continue
            if url in seen:
                continue
            if args.since_days and args.since_days > 0:
                if entry_time(e) < datetime.now(timezone.utc) - timedelta(days=args.since_days):
                    continue
            dom = urlparse(url).netloc
            rss_txt = rss_text_from_entry(e, min_words=args.rss_min_words)  # cố lấy body từ RSS (ngưỡng riêng)
            to_fetch.append({
                "url": url,
                "title": getattr(e, "title", None),
                "publish_time": getattr(e, "published", None),
                "domain": dom,
                "rss_text": rss_txt,
            })

    print("[INFO] feeds={} | rss_entries={} | candidates={} | seen={}".format(
        feed_total, entry_total, len(to_fetch), len(seen)
    ))

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    ok = err = 0
    saved_urls = []

    # 1) Ghi ngay các bài có RSS body đủ dài ở domain hay chặn (PREFER_RSS)
    ready_items = [
        it for it in to_fetch
        if it.get("rss_text") and it["domain"] in PREFER_RSS
        and word_count(it["rss_text"]) >= args.rss_min_words
    ]

    with open(args.out, "w", encoding="utf-8") as fo:
        for it in ready_items:
            rec = {
                "id": uuid.uuid4().hex,
                "url": it["url"],
                "crawl_time": datetime.now().astimezone().isoformat(),
                "domain": it["domain"],
                "source_type": "news",
                "lang": "vi",
                "doc_id": "news_{}".format(uuid.uuid4().hex[:10]),
                "title": it["title"],
                "publish_time": it["publish_time"],
                "article_text": it["rss_text"],
                "robots_cache": "unknown",
                "license": "unknown",
            }
            with LOCK:
                fo.write(json.dumps(rec, ensure_ascii=False) + "\n")
                ok += 1
                saved_urls.append(it["url"])
                if args.print_debug and ok <= 5:
                    print("[OK][rss]", it["url"])

        # 2) Các item còn lại → fetch web & trích như cũ
        fetch_items = [it for it in to_fetch if it not in ready_items]
        with ThreadPoolExecutor(max_workers=args.workers) as ex:
            futures = {
                ex.submit(
                    fetch_article, it["url"], it["domain"],
                    15, 2, args.delay, args.min_words, args.ua
                ): it for it in fetch_items
            }
            for fut in as_completed(futures):
                it = futures[fut]
                try:
                    text = fut.result()
                    # Nếu fetch ngắn mà có RSS → dùng RSS làm fallback (ngưỡng riêng)
                    if (not text or word_count(text) < args.min_words) and it.get("rss_text"):
                        if word_count(it["rss_text"]) >= args.rss_min_words:
                            text = it["rss_text"]
                    if not text or word_count(text) < args.min_words:
                        raise RuntimeError("extracted too short/None")

                    rec = {
                        "id": uuid.uuid4().hex,
                        "url": it["url"],
                        "crawl_time": datetime.now().astimezone().isoformat(),
                        "domain": it["domain"],
                        "source_type": "news",
                        "lang": "vi",
                        "doc_id": "news_{}".format(uuid.uuid4().hex[:10]),
                        "title": it["title"],
                        "publish_time": it["publish_time"],
                        "article_text": text,
                        "robots_cache": "unknown",
                        "license": "unknown",
                    }
                    with LOCK:
                        fo.write(json.dumps(rec, ensure_ascii=False) + "\n")
                        ok += 1
                        saved_urls.append(it["url"])
                        if args.print_debug and ok <= 5:
                            print("[OK]", it["url"])
                except Exception as e:
                    # Nếu bị chặn & có rss_text → vẫn ghi bằng rss để không mất dữ liệu
                    used_rss = False
                    if it.get("rss_text") and word_count(it["rss_text"]) >= args.rss_min_words:
                        rec = {
                            "id": uuid.uuid4().hex,
                            "url": it["url"],
                            "crawl_time": datetime.now().astimezone().isoformat(),
                            "domain": it["domain"],
                            "source_type": "news",
                            "lang": "vi",
                            "doc_id": "news_{}".format(uuid.uuid4().hex[:10]),
                            "title": it["title"],
                            "publish_time": it["publish_time"],
                            "article_text": it["rss_text"],
                            "robots_cache": "unknown",
                            "license": "unknown",
                        }
                        with LOCK:
                            fo.write(json.dumps(rec, ensure_ascii=False) + "\n")
                            ok += 1
                            saved_urls.append(it["url"])
                            used_rss = True
                            if args.print_debug and ok <= 5:
                                print("[OK][rss-fb]", it["url"])
                    if not used_rss:
                        err += 1
                        if args.print_debug:
                            print("[ERR]", it["url"], "->", repr(e))

    if saved_urls and not args.ignore_state:
        append_state(args.state, saved_urls)

    print("[INFO] saved={} | errors={} -> {}".format(ok, err, args.out))

if __name__ == "__main__":
    main()
