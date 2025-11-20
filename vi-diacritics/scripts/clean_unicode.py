# -*- coding: utf-8 -*-
import argparse, json, os, re, unicodedata
from collections import Counter

# Nhóm ký tự vô hình/định dạng cần loại
INVISIBLES = {
    # zero-width & BOM
    "\u200B", "\u200C", "\u200D", "\u200E", "\u200F", "\uFEFF",
    # soft hyphen, word joiner, MVS
    "\u00AD", "\u2060", "\u180E",
    # Bidi embedding/override & isolates
    "\u202A", "\u202B", "\u202C", "\u202D", "\u202E",
    "\u2066", "\u2067", "\u2068", "\u2069",
}
# Variation Selectors FE00–FE0F
INVISIBLES.update(chr(c) for c in range(0xFE00, 0xFE10))

NBSP = "\u00A0"; NNBSP = "\u202F"
LINE_SEP = {"\u2028", "\u2029"}  # Zl/Zp

VI_DIAC = set("ăâđêôơưáàảãạắằẳẵặấầẩẫậéèẻẽẹếềểễệíìỉĩịóòỏõọốồổỗộớờởỡợúùủũụứừửữựỳýỵỷỹ")

def strip_vi(s: str) -> str:
    s = s.replace("Đ","D").replace("đ","d")
    s = unicodedata.normalize("NFD", s)
    return "".join(ch for ch in s if unicodedata.category(ch) != "Mn")

def clean_text(s: str) -> str:
    if not s: return s
    s = unicodedata.normalize("NFC", s)
    # Thay line separators đặc biệt thành \n
    for ch in LINE_SEP: s = s.replace(ch, "\n")
    # Bỏ invisibles
    for ch in INVISIBLES: s = s.replace(ch, "")
    # Chuẩn hóa khoảng trắng không-breaking → space
    s = s.replace(NBSP, " ").replace(NNBSP, " ")
    # Thay mọi Zs khác thành space
    s = "".join((" " if unicodedata.category(ch) == "Zs" else ch) for ch in s)
    # Loại control (Cc) trừ \t \n \r
    s = "".join(ch for ch in s if not (unicodedata.category(ch) == "Cc" and ch not in "\t\n\r"))
    # Nén khoảng trắng
    s = re.sub(r"[ \t]+", " ", s)
    # Chuẩn hóa cuối
    return unicodedata.normalize("NFC", s.strip())

def scan_hidden(s: str, keep_limit=30):
    ctr = Counter()
    for ch in s:
        cat = unicodedata.category(ch)
        if ch in ("\n","\r","\t"," "): continue
        # Báo cáo các loại hay gây cảnh báo
        if (ch in INVISIBLES) or (cat in ("Cf","Cc","Zl","Zp")):
            ctr[(ch, f"U+{ord(ch):04X}", cat, unicodedata.name(ch, "?"))] += 1
    return ctr.most_common(keep_limit)

def process_record(rec, rebuild_src=False):
    # Clean tất cả string fields
    for k, v in list(rec.items()):
        if isinstance(v, str):
            rec[k] = clean_text(v)
    # Tái tạo text_src từ text_tgt (đảm bảo “không dấu” sạch)
    if rebuild_src and "text_tgt" in rec:
        rec["text_src"] = strip_vi(rec["text_tgt"])
    return rec

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="inp", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--mode", choices=["scan","fix"], default="fix")
    ap.add_argument("--rebuild_src", action="store_true")
    ap.add_argument("--limit", type=int, default=30)
    args = ap.parse_args()

    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    total = kept = 0
    global_weird = Counter()

    with open(args.out, "w", encoding="utf-8") as fo, open(args.inp, "r", encoding="utf-8") as fi:
        for line in fi:
            total += 1
            try:
                rec = json.loads(line)
            except:
                continue
            if args.mode == "scan":
                for k, v in rec.items():
                    if isinstance(v, str):
                        for item, c in scan_hidden(v, keep_limit=9999):
                            global_weird[item] += c
                kept += 1
            else:
                rec = process_record(rec, rebuild_src=args.rebuild_src)
                fo.write(json.dumps(rec, ensure_ascii=False) + "\n")
                kept += 1

    if args.mode == "scan":
        print(f"[SCAN] lines={total}, scanned={kept}")
        top = global_weird.most_common(args.limit)
        if not top:
            print("No suspicious hidden/format characters found.")
        else:
            print("Top suspicious chars:")
            for (ch,u,cat,name), c in top:
                sample = ch if ch.strip() else repr(ch)
                print(f"  {u} {cat} {name:<34} x {c}  sample={sample}")
    else:
        print(f"[FIX] lines={total} -> wrote={kept}  -> {args.out}")

if __name__ == "__main__":
    main()
