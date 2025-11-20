# -*- coding: utf-8 -*-
import argparse, json, re, unicodedata, uuid, os

VI_DIAC = set("ăâđêôơưáàảãạắằẳẵặấầẩẫậéèẻẽẹếềểễệíìỉĩịóòỏõọốồổỗộớờởỡợúùủũụứừửữựỳýỵỷỹ")
def strip_vi(s: str) -> str:
    s = s.replace("Đ","D").replace("đ","d")
    s = unicodedata.normalize("NFD", s)
    return "".join(ch for ch in s if unicodedata.category(ch) != "Mn")

def split_sentences(text: str):
    return [s.strip() for s in re.split(r"(?<=[\.\!\?…])\s+", text) if s.strip()]

def has_vietnamese_diacritic(s: str) -> bool:
    t = s.lower()
    return any(ch in t for ch in VI_DIAC)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="inp", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--min_words", type=int, default=4)
    ap.add_argument("--max_words", type=int, default=128)
    args = ap.parse_args()

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    n_in = n_out = 0
    with open(args.out, "w", encoding="utf-8") as fo, open(args.inp, "r", encoding="utf-8") as fi:
        for line in fi:
            rec = json.loads(line); n_in += 1
            text = rec.get("extract","")
            for i, sent in enumerate(split_sentences(text)):
                toks = sent.split()
                if not (args.min_words <= len(toks) <= args.max_words):
                    continue
                # bỏ câu không có dấu tiếng Việt (ít hữu ích cho phục hồi dấu)
                if not has_vietnamese_diacritic(sent):
                    continue
                tgt = re.sub(r"\s+", " ", sent).strip()
                src = strip_vi(tgt)
                item = {
                    "id": uuid.uuid4().hex,
                    "url": rec.get("url"),
                    "title": rec.get("title"),
                    "source_type": "wiki",
                    "lang": "vi",
                    "text_tgt": tgt,
                    "text_src": src,
                    "sentence_idx": i,
                    "len_words": len(toks),
                }
                fo.write(json.dumps(item, ensure_ascii=False) + "\n")
                n_out += 1
    print(f"Processed {n_in} pages -> {n_out} sentences | {args.out}")

if __name__ == "__main__":
    main()
