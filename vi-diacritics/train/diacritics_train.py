# -*- coding: utf-8 -*-
import os, json, argparse, math, random
from pathlib import Path
from typing import List, Dict, Tuple
import torch, torch.nn as nn
from torch.utils.data import Dataset, DataLoader
from tqdm import tqdm

PAD, BOS, EOS = "<pad>", "<bos>", "<eos>"

def read_jsonl(path: Path) -> List[Dict]:
    rows = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            try:
                r = json.loads(line)
                src = r.get("text_src", "").strip()
                tgt = r.get("text_tgt", "").strip()
                if src and tgt:
                    rows.append({"src": src, "tgt": tgt})
            except:
                pass
    return rows

def build_vocab(samples: List[Dict]) -> Tuple[Dict[str,int], Dict[int,str]]:
    chars = set()
    for r in samples:
        chars.update(list(r["src"]))
        chars.update(list(r["tgt"]))
    itos = [PAD, BOS, EOS] + sorted(chars)
    stoi = {ch:i for i,ch in enumerate(itos)}
    return stoi, {i:ch for ch,i in stoi.items()}

def encode(s: str, stoi: Dict[str,int]) -> List[int]:
    return [stoi.get(ch, stoi[PAD]) for ch in list(s)]

def pad_to_max(seqs: List[List[int]], pad_id: int) -> Tuple[torch.Tensor, torch.Tensor]:
    m = max(len(x) for x in seqs)
    out = torch.full((len(seqs), m), pad_id, dtype=torch.long)
    mask = torch.ones((len(seqs), m), dtype=torch.bool)  # True = keep, False = pad
    for i, s in enumerate(seqs):
        out[i, :len(s)] = torch.tensor(s, dtype=torch.long)
        mask[i, :len(s)] = False  # nn.Transformer expects masked positions True; we use separate mask later
    return out, mask  # mask here is "is_pad" mask flipped later as needed

class PairDataset(Dataset):
    def __init__(self, path: Path):
        self.rows = read_jsonl(path)
    def __len__(self): return len(self.rows)
    def __getitem__(self, idx): return self.rows[idx]

def collate(batch, stoi):
    src_ids = [encode(b["src"], stoi) for b in batch]
    tgt_ids = [encode(b["tgt"], stoi) for b in batch]
    # decoder inputs: BOS + tgt ; targets: tgt + EOS
    bos, eos, pad = stoi[BOS], stoi[EOS], stoi[PAD]
    dec_in = [[bos] + t for t in tgt_ids]
    tgt_y  = [t + [eos] for t in tgt_ids]

    src_pad, _ = pad_to_max(src_ids, pad)
    din_pad, _ = pad_to_max(dec_in, pad)
    tgt_pad, _ = pad_to_max(tgt_y, pad)

    return src_pad, din_pad, tgt_pad

class PositionalEncoding(nn.Module):
    def __init__(self, d_model, max_len=4096):
        super().__init__()
        pe = torch.zeros(max_len, d_model)
        pos = torch.arange(0, max_len, dtype=torch.float).unsqueeze(1)
        div = torch.exp(torch.arange(0, d_model, 2).float() * (-math.log(10000.0) / d_model))
        pe[:, 0::2] = torch.sin(pos * div)
        pe[:, 1::2] = torch.cos(pos * div)
        self.register_buffer("pe", pe.unsqueeze(0))  # (1, L, D)
    def forward(self, x):
        return x + self.pe[:, :x.size(1), :]

class CharTransformer(nn.Module):
    def __init__(self, vocab_size, d_model=256, nhead=4, num_layers=4, dim_ff=512, dropout=0.1):
        super().__init__()
        self.src_emb = nn.Embedding(vocab_size, d_model)
        self.tgt_emb = nn.Embedding(vocab_size, d_model)
        self.pos = PositionalEncoding(d_model)
        self.tf = nn.Transformer(
            d_model=d_model, nhead=nhead,
            num_encoder_layers=num_layers, num_decoder_layers=num_layers,
            dim_feedforward=dim_ff, dropout=dropout, batch_first=True
        )
        self.out = nn.Linear(d_model, vocab_size)

    def forward(self, src, tgt_in, src_key_padding_mask, tgt_key_padding_mask, tgt_mask):
        # Embedding + PE
        src = self.pos(self.src_emb(src))
        tgt = self.pos(self.tgt_emb(tgt_in))
        h = self.tf(
            src, tgt,
            src_key_padding_mask=src_key_padding_mask,   # True=pad
            tgt_key_padding_mask=tgt_key_padding_mask,
            tgt_mask=tgt_mask
        )
        return self.out(h)

def subsequent_mask(size: int) -> torch.Tensor:
    # (L, L) with True where future is masked
    return torch.triu(torch.ones(size, size, dtype=torch.bool), diagonal=1)

@torch.no_grad()
def evaluate(model, loader, device, pad_id):
    model.eval()
    loss_fn = nn.CrossEntropyLoss(ignore_index=pad_id)
    tot_loss = 0.0
    n_tok = 0
    char_correct = 0
    char_total = 0
    exact = 0
    for src, din, tgt in loader:
        src, din, tgt = src.to(device), din.to(device), tgt.to(device)
        src_pad = (src == pad_id)  # True=pad
        din_pad = (din == pad_id)
        L = din.size(1)
        tgt_mask = subsequent_mask(L).to(device)
        logits = model(src, din, src_pad, din_pad, tgt_mask)  # (B, L, V)
        loss = loss_fn(logits.reshape(-1, logits.size(-1)), tgt.reshape(-1))
        tot_loss += loss.item() * (tgt != pad_id).sum().item()
        n_tok += (tgt != pad_id).sum().item()
        # metrics
        pred = logits.argmax(-1)
        mask = (tgt != pad_id)
        char_correct += (pred.eq(tgt) & mask).sum().item()
        char_total += mask.sum().item()
        exact += (pred.masked_select(mask).view(src.size(0), -1).eq(
            tgt.masked_select(mask).view(src.size(0), -1)
        ).all(dim=1).sum().item())
    ppl = math.exp(tot_loss / max(1, n_tok))
    acc = char_correct / max(1, char_total)
    return ppl, acc, exact / len(loader.dataset)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--train", type=str, default="data/splits/diacritics/train.jsonl")
    ap.add_argument("--val",   type=str, default="data/splits/diacritics/val.jsonl")
    ap.add_argument("--test",  type=str, default="data/splits/diacritics/test.jsonl")
    ap.add_argument("--epochs", type=int, default=5)
    ap.add_argument("--bsz", type=int, default=64)
    ap.add_argument("--lr", type=float, default=3e-4)
    ap.add_argument("--d_model", type=int, default=256)
    ap.add_argument("--nhead", type=int, default=4)
    ap.add_argument("--layers", type=int, default=4)
    ap.add_argument("--ff", type=int, default=512)
    ap.add_argument("--dropout", type=float, default=0.1)
    ap.add_argument("--ckpt", type=str, default="checkpoints/char_transformer.pt")
    ap.add_argument("--vocab", type=str, default="checkpoints/vocab.json")
    args = ap.parse_args()

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print("Device:", device)

    train_ds = PairDataset(Path(args.train))
    val_ds   = PairDataset(Path(args.val))
    test_ds  = PairDataset(Path(args.test))

    # vocab từ train
    stoi, itoi = build_vocab(train_ds.rows)
    with open(args.vocab, "w", encoding="utf-8") as f:
        json.dump({"stoi": stoi, "itos": itoi}, f, ensure_ascii=False)

    def loader(ds, shuffle=False):
        return DataLoader(
            ds, batch_size=args.bsz, shuffle=shuffle,
            collate_fn=lambda b: collate(b, stoi)
        )

    train_loader = loader(train_ds, shuffle=True)
    val_loader   = loader(val_ds)
    test_loader  = loader(test_ds)

    pad_id = stoi[PAD]
    model = CharTransformer(
        vocab_size=len(stoi),
        d_model=args.d_model, nhead=args.nhead,
        num_layers=args.layers, dim_ff=args.ff, dropout=args.dropout
    ).to(device)
    opt = torch.optim.AdamW(model.parameters(), lr=args.lr)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=args.epochs)
    loss_fn = nn.CrossEntropyLoss(ignore_index=pad_id)

    best_val = 0.0
    for ep in range(1, args.epochs+1):
        model.train()
        pbar = tqdm(train_loader, desc=f"Epoch {ep}")
        for src, din, tgt in pbar:
            src, din, tgt = src.to(device), din.to(device), tgt.to(device)
            src_pad = (src == pad_id)
            din_pad = (din == pad_id)
            L = din.size(1)
            tgt_mask = subsequent_mask(L).to(device)

            logits = model(src, din, src_pad, din_pad, tgt_mask)
            loss = loss_fn(logits.reshape(-1, logits.size(-1)), tgt.reshape(-1))

            opt.zero_grad()
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            pbar.set_postfix(loss=f"{loss.item():.3f}")
        sched.step()

        val_ppl, val_acc, val_exact = evaluate(model, val_loader, device, pad_id)
        print(f"[VAL] ppl={val_ppl:.3f} | char_acc={val_acc:.4f} | exact={val_exact:.4f}")
        if val_acc > best_val:
            best_val = val_acc
            os.makedirs(os.path.dirname(args.ckpt), exist_ok=True)
            torch.save({"model": model.state_dict(), "stoi": stoi, "args": vars(args)}, args.ckpt)
            print("  → saved", args.ckpt)

    # test
    if os.path.exists(args.ckpt):
        ckpt = torch.load(args.ckpt, map_location=device)
        model.load_state_dict(ckpt["model"])
    test_ppl, test_acc, test_exact = evaluate(model, test_loader, device, pad_id)
    print(f"[TEST] ppl={test_ppl:.3f} | char_acc={test_acc:.4f} | exact={test_exact:.4f}")

if __name__ == "__main__":
    main()
