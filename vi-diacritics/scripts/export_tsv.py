# -*- coding: utf-8 -*-
import argparse, json, csv, os

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="inp", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    os.makedirs(os.path.dirname(args.out), exist_ok=True)

    with open(args.out, "w", encoding="utf-8", newline="") as fo, open(args.inp, "r", encoding="utf-8") as fi:
        w = csv.writer(fo, delimiter="\t")
        w.writerow(["src","tgt"])
        for line in fi:
            r = json.loads(line)
            w.writerow([r["text_src"], r["text_tgt"]])
    print("Wrote TSV ->", args.out)

if __name__ == "__main__":
    main()
