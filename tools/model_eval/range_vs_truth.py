"""
How often is the experts' flood share inside the 5-point range the app shows?

Runs the trained checkpoints (2 averaged views, as in the platform) on validation tiles that contain flood,
never on the sealed test split. One tile is 512 x 512 pixels. Needs the private training workspace:
    set CROPSHIELD_IR to the infrared_v1 folder, then
    python range_vs_truth.py <out.json> [every_nth_tile]
"""
import json, os, sys, time

sys.dont_write_bytecode = True
IR = os.environ["CROPSHIELD_IR"]
sys.path.insert(0, os.path.join(IR, "pipeline"))
import numpy as np
import torch
from common_ir import TileDataset, build_model, load_manifest, normalisation

FLOOD, CROP = 2, (0, 1, 2)          # crop = healthy + storm + flood


def view(x):                        # the second view: mirrored and turned
    return torch.rot90(torch.flip(x, (3,)), 2, (2, 3))


def unview(y):
    return torch.flip(torch.rot90(y, -2, (2, 3)), (3,))


def share(classes, known):
    crop = np.isin(classes, CROP) & known
    return 100 * ((classes == FLOOD) & known).sum() / crop.sum() if crop.sum() else None


def main():
    out_path, nth = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 1
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    rows = [r for r in load_manifest("val") if int(r["px_flood"]) > 0][::nth]
    report = {"split": "validation, tiles with flood", "tiles": len(rows), "models": {}}
    for run, mode in (("ir_nrg", "nrg"), ("ir_rgb", "rgb")):
        ck = torch.load(os.path.join(IR, "runs", run, "best_model.pt"), map_location="cpu", weights_only=False)
        model = build_model(None)
        model.load_state_dict(ck["state_dict"])
        model.eval().to(dev)
        mean, std = (torch.tensor(v, device=dev).view(1, 3, 1, 1) for v in normalisation(mode))
        pairs, t0 = [], time.time()
        with torch.no_grad(), torch.autocast(dev, dtype=torch.float16, enabled=dev == "cuda"):
            for x, y in torch.utils.data.DataLoader(TileDataset(rows, mode, train=False), batch_size=4):
                x = (x.to(dev) - mean) / std
                p = torch.softmax(model(x).float(), 1) + unview(torch.softmax(model(view(x)).float(), 1))
                for guess, truth in zip(p.argmax(1).cpu().numpy(), y.numpy()):
                    pair = share(guess, truth != 255), share(truth, truth != 255)
                    if None not in pair:
                        pairs.append(pair)
        guess, truth = np.array(pairs).T
        off = np.abs(guess - truth)
        start = np.minimum(95, guess // 5 * 5)
        report["models"][run] = res = {
            "tiles": len(pairs), "inside_shown_range": round(float(((truth >= start) & (truth <= start + 5)).mean()), 3),
            **{f"within_{n}_points": round(float((off <= n).mean()), 3) for n in (5, 10, 20)},
            "median_error_points": round(float(np.median(off)), 2), "mean_error_points": round(float((guess - truth).mean()), 2)}
        print(run, res, "seconds", round(time.time() - t0), flush=True)
    json.dump(report, open(out_path, "w"), indent=1)


if __name__ == "__main__":
    main()
