"""
How much accuracy is lost when fewer test-time views are averaged?

Runs the trained PyTorch checkpoints on the SAME validation tiles that were used during training
(never the sealed test split) and reports pooled flood metrics for 1, 2, 4 and 8 averaged views.

Needs the private training workspace, so it cannot run from a fresh clone:
    set CROPSHIELD_IR to the infrared_v1 folder, then
    python views_vs_accuracy.py <out.json> [every_nth_tile]
"""
import csv, json, os, random, sys, time

sys.dont_write_bytecode = True
IR = os.environ["CROPSHIELD_IR"]
sys.path.insert(0, os.path.join(IR, "pipeline"))
import numpy as np
import torch
from common_ir import TileDataset, build_model, confusion, load_manifest, metrics_from_cm, normalisation

VIEWS = {"1 view": (0,), "2 views": (0, 6), "4 views": (0, 2, 4, 6), "8 views": tuple(range(8))}


def view(x, k):
    if k >= 4:
        x = torch.flip(x, (3,))
    return torch.rot90(x, k % 4, (2, 3))


def unview(y, k):
    y = torch.rot90(y, -(k % 4), (2, 3))
    return torch.flip(y, (3,)) if k >= 4 else y


def main():
    out_path, nth = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 1
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    val = load_manifest("val")
    dmg = {r["field_id"] for r in val if int(r["px_storm"]) > 0 or int(r["px_flood"]) > 0}
    rows = [r for r in val if r["field_id"] in dmg]
    others = [r for r in val if r["field_id"] not in dmg]
    rows += random.Random(42).sample(others, min(400, len(others)))   # same choice as training
    rows = rows[::nth]
    report = {"split": "validation", "tiles": len(rows), "device": dev, "models": {}}
    for run, mode in (("ir_nrg", "nrg"), ("ir_rgb", "rgb")):
        ck = torch.load(os.path.join(IR, "runs", run, "best_model.pt"), map_location="cpu", weights_only=False)
        model = build_model(None)
        model.load_state_dict(ck["state_dict"])
        model.eval().to(dev)
        mean, std = (torch.tensor(v, device=dev).view(1, 3, 1, 1) for v in normalisation(mode))
        cms = {k: np.zeros((4, 4), np.int64) for k in VIEWS}
        dl = torch.utils.data.DataLoader(TileDataset(rows, mode, train=False), batch_size=4)
        t0 = time.time()
        with torch.no_grad(), torch.autocast(dev, dtype=torch.float16, enabled=dev == "cuda"):
            for x, y in dl:
                x = (x.to(dev) - mean) / std
                probs = [unview(torch.softmax(model(view(x, k)).float(), 1), k) for k in range(8)]
                g = y.numpy().astype(np.uint8)
                for name, ks in VIEWS.items():
                    p = sum(probs[k] for k in ks).argmax(1).cpu().numpy().astype(np.uint8)
                    for j in range(len(g)):
                        cms[name] += confusion(g[j], p[j])
        res = {}
        for name, cm in cms.items():
            m = metrics_from_cm(cm)
            res[name] = {"flood_iou": round(m["flood"]["iou"], 4), "flood_precision": round(m["flood"]["precision"], 4),
                         "flood_recall": round(m["flood"]["recall"], 4), "pixel_accuracy": round(m["pixel_accuracy"], 4)}
            print(run, name, res[name], flush=True)
        report["models"][run] = res
        print(run, "seconds", round(time.time() - t0), flush=True)
    json.dump(report, open(out_path, "w"), indent=1)


if __name__ == "__main__":
    main()
