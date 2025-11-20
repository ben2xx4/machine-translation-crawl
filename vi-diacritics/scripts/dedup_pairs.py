# -*- coding: utf-8 -*-
import argparse, json, os, re, hashlib

# dùng bộ clean đã viết để loại invisible chars + chuẩn hóa NFC
from scripts.clean_unicode import clean_text, strip_vi

# Ký tự chấm câu dùng cho chuẩn hóa gần-trùng
PUNC = r"""!"#$%&'()*+,\-./:;<=>?@[\]^_`{|}~“”’…"""

def normalize_for_dedup(s: str) -> str:
    s = s.lower().strip()
    s = re.sub(rf"[{re.escape(PUNC)}]+", " ", s)
    s = re.sub(r"\s+", " ", s)
    return s

def looks_like_noise(s: str) -> bool:
    if re.search(r"https?://|www\.", s): return True
    if re.search(r"\S+@\S+", s): return True
    toks = s.split()
    if not toks: return True
    num_ratio = sum(t.isdigit() for t in toks) / max(1, len(toks))
    return num_ratio > 0.5

def has_vi_diacritic(s: str) -> bool:
    t = s.lower()
    return any(ch in t for ch in "ăâđêôơưáàảãạắằẳẵặấầẩẫậéèẻẽẹếềểễệíìỉĩịóòỏõọốồổỗộớờởỡợúùủũụứừửữựỳýỵỷỹ")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="inp", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--min_words", type=int, default=4)
    ap.add_argument("--max_words", type=int, default=128)
    args = ap.parse_args()

    out_dir = os.path.dirname(args.out)
    if out_dir: os.makedirs(out_dir, exist_ok=True)

    seen = set()
    kept = total = 0

    with open(args.out, "w", encoding="utf-8") as fo, open(args.inp, "r", encoding="utf-8") as fi:
        for line in fi:
            total += 1
            try:
                r = json.loads(line)
            except Exception:
                continue

            # 🔧 làm sạch & tái tạo src để đảm bảo "không dấu" chuẩn
            tgt = clean_text((r.get("text_tgt") or ""))
            if not tgt:
                continue
            src = strip_vi(tgt)

            # Ghi đè bản sạch vào record
            r["text_tgt"] = tgt
            r["text_src"] = src

            # lọc chất lượng
            lw = len(tgt.split())
            if lw < args.min_words or lw > args.max_words:
                continue
            if looks_like_noise(tgt):
                continue
            if not has_vi_diacritic(tgt):
                continue

            # khử trùng lặp gần dựa trên target đã chuẩn hóa
            key = hashlib.md5(normalize_for_dedup(tgt).encode("utf-8")).hexdigest()
            if key in seen:
                continue
            seen.add(key)

            fo.write(json.dumps(r, ensure_ascii=False) + "\n")
            kept += 1

    print(f"Dedup/Filter: in={total} -> kept={kept} | {args.out}")

if __name__ == "__main__":
    main()
