# -*- coding: utf-8 -*-
import argparse, json, os, hashlib

# dảm bảo mọi output sau split đều sạch hoàn toàn
from scripts.clean_unicode import clean_text, strip_vi

def doc_key(rec):
    # ưu tiên URL; nếu không có dùng title; cuối cùng source_type:id
    return rec.get("url") or rec.get("title") or f"{rec.get('source_type','?')}:{rec.get('id','?')}"

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="inp", required=True)
    ap.add_argument("--out_dir", required=True)
    ap.add_argument("--train", type=int, default=90)
    ap.add_argument("--val", type=int, default=5)
    ap.add_argument("--test", type=int, default=5)
    args = ap.parse_args()
    assert args.train + args.val + args.test == 100, "train+val+test phải = 100"

    os.makedirs(args.out_dir, exist_ok=True)
    paths = {
        "train": os.path.join(args.out_dir, "train.jsonl"),
        "val":   os.path.join(args.out_dir, "val.jsonl"),
        "test":  os.path.join(args.out_dir, "test.jsonl"),
    }
    files = {k: open(v, "w", encoding="utf-8") for k, v in paths.items()}
    cnt = {"train":0, "val":0, "test":0}

    with open(args.inp, "r", encoding="utf-8") as fi:
        for line in fi:
            try:
                rec = json.loads(line)
            except Exception:
                continue

            # 🔧 làm sạch ngay trước khi ghi ra
            if "text_tgt" in rec:
                rec["text_tgt"] = clean_text(rec["text_tgt"])
                rec["text_src"] = strip_vi(rec["text_tgt"])

            # chọn split theo hash của "document key"
            k = doc_key(rec)
            h = int(hashlib.md5(k.encode("utf-8")).hexdigest(), 16) % 100
            split = "train" if h < args.train else ("val" if h < args.train + args.val else "test")

            files[split].write(json.dumps(rec, ensure_ascii=False) + "\n")
            cnt[split] += 1

    for f in files.values(): f.close()
    print(f"Split -> train={cnt['train']} | val={cnt['val']} | test={cnt['test']} | out_dir={args.out_dir}")

if __name__ == "__main__":
    main()
