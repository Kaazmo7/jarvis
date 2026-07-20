"""Phase 11 wake-word training, step 3: compute openwakeword features for the
negative (fma/fsd50k/librispeech) and positive (synthetic "Jarvis") clips,
train a small FCN classifier on them (mirrors openWakeWord's own
notebooks/training_models.ipynb recipe, using this project's own data_prep.py
instead of the fragile openwakeword.data module -- see its docstring), and
export to ONNX.

This is the "modest base model" half of the two-stage approach -- expect a
mediocre false-accept rate before the personal verifier model (step 5) is
added. Run: .venv\\Scripts\\python.exe wakeword_training\\03_train_base_model.py
"""
import collections
import random
import sys
from pathlib import Path

import numpy as np
import torch
from numpy.lib.format import open_memmap
from torch import nn

# torch's newer ONNX exporter prints a unicode checkmark on success, which
# crashes on Windows' default cp1252 console encoding -- unrelated to the
# model itself.
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import openwakeword.utils  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import data_prep  # noqa: E402

DATA_DIR = Path(__file__).parent / "data"
VOICE_MODELS_DIR = Path(__file__).resolve().parent.parent / "voice_models"
CLIP_SIZE_SECONDS = 3
CLIP_SIZE = 16000 * CLIP_SIZE_SECONDS
MODEL_NAME = "jarvis"
# Caps total negative volume to a couple hours -- deliberately far short of
# the 30,000 hours production openWakeWord models use; this is the "modest
# base model" half, not an attempt to match that scale. Kept small (~5 min at
# the measured ~30x realtime throughput) so a full run survives one sitting.
MAX_SECS_PER_NEGATIVE_FILE = 8
NEGATIVE_LIMIT_PER_DIR = 400


def _features() -> "openwakeword.utils.AudioFeatures":
    return openwakeword.utils.AudioFeatures(
        melspec_model_path=str(VOICE_MODELS_DIR / "melspectrogram.onnx"),
        embedding_model_path=str(VOICE_MODELS_DIR / "embedding_model.onnx"),
    )


def negative_source_dirs() -> list[str]:
    return [
        str(DATA_DIR / "fma_sample" / "fma_sample"),
        str(DATA_DIR / "fsd50k_sample" / "fsd50k_sample"),
        str(DATA_DIR / "librispeech_clips"),
    ]


def compute_negative_features() -> np.ndarray:
    out_path = DATA_DIR / "negative_features.npy"
    if out_path.exists():
        print(f"Reusing cached {out_path}")
        return np.load(out_path)

    negative_paths = [
        p for p, _ in data_prep.list_wav_paths(negative_source_dirs(), min_secs=0.5, max_secs=60 * 30, limit_per_dir=NEGATIVE_LIMIT_PER_DIR)
    ]
    random.shuffle(negative_paths)
    print(f"{len(negative_paths)} negative source files, up to {MAX_SECS_PER_NEGATIVE_FILE}s each "
          f"(~{len(negative_paths) * MAX_SECS_PER_NEGATIVE_FILE / 3600:.1f}h worst case)", flush=True)

    F = _features()
    n_feature_cols = F.get_embedding_shape(CLIP_SIZE_SECONDS)
    # Generous upper bound on rows; trimmed to the real count at the end.
    N_max = int(len(negative_paths) * MAX_SECS_PER_NEGATIVE_FILE / CLIP_SIZE_SECONDS) + 64
    raw_path = DATA_DIR / "negative_features_raw.npy"
    fp = open_memmap(str(raw_path), mode="w+", dtype=np.float32, shape=(N_max, n_feature_cols[0], n_feature_cols[1]))

    row_counter = 0
    for i, batch in enumerate(data_prep.negative_windows(negative_paths, CLIP_SIZE, MAX_SECS_PER_NEGATIVE_FILE, batch_size=64)):
        features = F.embed_clips(x=batch, batch_size=1024, ncpu=1)
        take = min(features.shape[0], N_max - row_counter)
        fp[row_counter : row_counter + take, :, :] = features[:take]
        row_counter += take
        if i % 5 == 0:
            print(f"  negative features: {row_counter}/{N_max} rows (~{row_counter * CLIP_SIZE_SECONDS / 3600:.2f}h)")
        if row_counter >= N_max:
            break
    fp.flush()
    result = np.array(fp[:row_counter])  # copy out of the mmap before releasing it
    del fp  # release the memmap's file handle -- Windows locks the file otherwise
    raw_path.unlink()
    np.save(out_path, result)
    return result


def compute_positive_features() -> np.ndarray:
    out_path = DATA_DIR / "positive_features.npy"
    if out_path.exists():
        print(f"Reusing cached {out_path}")
        return np.load(out_path)

    positive_paths = [p for p, _ in data_prep.list_wav_paths([str(DATA_DIR / "positive_clips")], min_secs=0.1, max_secs=3.0)]
    background_paths = [p for p, _ in data_prep.list_wav_paths(negative_source_dirs(), min_secs=1.0, max_secs=60)]
    print(f"{len(positive_paths)} positive clips, mixing against {len(background_paths)} background clips")

    F = _features()
    n_feature_cols = F.get_embedding_shape(CLIP_SIZE_SECONDS)
    raw_path = DATA_DIR / "positive_features_raw.npy"
    fp = open_memmap(str(raw_path), mode="w+", dtype=np.float32, shape=(len(positive_paths), n_feature_cols[0], n_feature_cols[1]))

    batch: list[np.ndarray] = []
    row_counter = 0
    for path in positive_paths:
        mixed = data_prep.mix_positive_with_background(path, background_paths, CLIP_SIZE)
        batch.append(mixed)
        if len(batch) >= 16:
            features = F.embed_clips(np.stack(batch), batch_size=256)
            fp[row_counter : row_counter + features.shape[0]] = features
            row_counter += features.shape[0]
            batch = []
    if batch:
        features = F.embed_clips(np.stack(batch), batch_size=256)
        fp[row_counter : row_counter + features.shape[0]] = features
        row_counter += features.shape[0]
    fp.flush()
    result = np.array(fp[:row_counter])
    del fp
    raw_path.unlink()
    np.save(out_path, result)
    return result


def train(X: np.ndarray, y: np.ndarray) -> nn.Module:
    layer_dim = 32
    fcn = nn.Sequential(
        nn.Flatten(),
        nn.Linear(X.shape[1] * X.shape[2], layer_dim),
        nn.LayerNorm(layer_dim),
        nn.ReLU(),
        nn.Linear(layer_dim, layer_dim),
        nn.LayerNorm(layer_dim),
        nn.ReLU(),
        nn.Linear(layer_dim, 1),
        nn.Sigmoid(),
    )
    optimizer = torch.optim.Adam(fcn.parameters(), lr=0.001)
    loader = torch.utils.data.DataLoader(
        torch.utils.data.TensorDataset(torch.from_numpy(X), torch.from_numpy(y)),
        batch_size=512,
        shuffle=True,
    )

    # The reference recipe downweights positives 10x to bias toward fewer
    # false-accepts -- but that assumes a dataset shaped like theirs (positive
    # count comparable to or larger than negative count). Our positive set is
    # far *smaller* than the negative set (84 vs ~2000), so stacking their
    # fixed 10x on top of our own ~23x natural imbalance created a ~235x skew
    # and the model collapsed to a constant output that ignores its input
    # entirely (verified directly: loss dropped but predictions never varied).
    # Balance for our actual class counts instead, still favoring negatives
    # by a modest, explicit factor (not blindly inherited) to bias toward
    # precision -- 04_evaluate.py's false-accept measurement is the real
    # check on whether this factor is right, not this number in isolation.
    n_pos = int((y == 1).sum())
    n_neg = int((y == 0).sum())
    pos_weight = (n_neg / n_pos) * 0.5
    print(f"n_pos={n_pos} n_neg={n_neg} pos_weight={pos_weight:.2f} (negatives still favored 2x within a balanced base)")

    n_epochs = 15
    history: dict = collections.defaultdict(list)
    for epoch in range(n_epochs):
        for xb, yb in loader:
            weights = torch.ones(yb.shape[0])
            weights[yb.flatten() == 1] = pos_weight
            optimizer.zero_grad()
            preds = fcn(xb)
            loss = torch.nn.functional.binary_cross_entropy(preds, yb, weights[..., None])
            loss.backward()
            optimizer.step()
            history["loss"].append(float(loss.detach()))
        print(f"epoch {epoch + 1}/{n_epochs}: loss={history['loss'][-1]:.4f}")
    return fcn


def main() -> None:
    negative_features = compute_negative_features()
    print(f"negative_features shape: {negative_features.shape}")

    positive_features = compute_positive_features()
    print(f"positive_features shape: {positive_features.shape}")

    X = np.vstack((negative_features, positive_features))
    y = np.array([0] * len(negative_features) + [1] * len(positive_features)).astype(np.float32)[..., None]

    fcn = train(X, y)

    output_path = DATA_DIR / f"{MODEL_NAME}.onnx"
    torch.onnx.export(fcn, (torch.zeros((1, X.shape[1], X.shape[2])),), str(output_path))
    print(f"Exported {output_path}")


if __name__ == "__main__":
    sys.exit(main())
