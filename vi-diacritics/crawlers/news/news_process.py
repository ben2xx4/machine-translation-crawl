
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
