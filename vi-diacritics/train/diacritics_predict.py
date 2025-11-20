# -*- coding: utf-8 -*-
import json, argparse, torch, torch.nn as nn
from pathlib import Path
from diacritics_train import CharTransformer, subsequent_mask, PAD, BOS, EOS

@torch.no_grad()
def greedy_decode(model, stoi, itoi, src_text, max_len=512, device="cpu"):
    pad, bos, eos = stoi[PAD], stoi[BOS], stoi[EOS]
    # encode src
    src = torch.tensor([[stoi.get(ch, pad) for ch in src_text]], dtype=torch.long, device=device)
    src_pad = (src == pad)
    # start with BOS
    out = torch.tensor([[bos]], dtype=torch.long, device=device)
    for _ in range(max_len):
        L = out.size(1)
        logits = model(src, out, src_pad, (out==pad), subsequent_mask(L).to(device))
        nxt = logits[:, -1, :].argmax(-1).unsqueeze(1)  # (B,1)
        out = torch.cat([out, nxt], dim=1)
        if nxt.item() == eos:
            break
    ids = out.squeeze(0).tolist()[1:]  # drop BOS
    if eos in ids:
        ids = ids[:ids.index(eos)]
    return "".join(itoi[str(i)] if isinstance(itoi, dict) else itoi[i] for i in ids)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", type=str, default="checkpoints/char_transformer.pt")
    ap.add_argument("--vocab", type=str, default="checkpoints/vocab.json")
    ap.add_argument("--text", type=str, required=True, help="câu không dấu")
    args = ap.parse_args()

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    with open(args.vocab, "r", encoding="utf-8") as f:
        v = json.load(f)
    stoi = v["stoi"]; itoi = v["itos"]

    model_args = torch.load(args.ckpt, map_location=device)["args"]
    model = CharTransformer(
        vocab_size=len(stoi),
        d_model=model_args["d_model"],
        nhead=model_args["nhead"],
        num_layers=model_args["layers"],
        dim_ff=model_args["ff"],
        dropout=model_args["dropout"]
    ).to(device)
    state = torch.load(args.ckpt, map_location=device)["model"]
    model.load_state_dict(state)
    model.eval()

    out = greedy_decode(model, stoi, itoi, args.text, device=device)
    print(out)

if __name__ == "__main__":
    main()
