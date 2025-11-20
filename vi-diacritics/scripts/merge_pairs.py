# -*- coding: utf-8 -*-
import argparse, json, os, glob

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--inputs", nargs="+", required=True, help="list of jsonl or globs")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    paths = []
    for p in args.inputs:
        if any(ch in p for ch in "*?[]"):
            paths.extend(glob.glob(p))
        else:
            paths.append(p)

    cnt = 0
    with open(args.out, "w", encoding="utf-8") as fo:
        for path in paths:
            with open(path, "r", encoding="utf-8") as fi:
                for line in fi:
                    fo.write(line)
                    cnt += 1
    print(f"Merged {len(paths)} files -> {cnt} lines | {args.out}")

if __name__ == "__main__":
    main()
