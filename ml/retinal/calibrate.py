"""Temperature-scaling calibration, ECE, reliability diagram, and abstention threshold tuning."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from ml.retinal.preprocessing import load_retinal_config, preprocess_fundus_image


def apply_temperature_scaling(probs: np.ndarray, temperature: float) -> np.ndarray:
    """Apply temperature scaling in log-probability space and renormalize."""
    eps = 1e-12
    log_probs = np.log(np.clip(probs, eps, 1.0))
    scaled = log_probs / max(float(temperature), 1e-3)
    scaled -= np.max(scaled, axis=-1, keepdims=True)
    exp_vals = np.exp(scaled)
    return exp_vals / np.sum(exp_vals, axis=-1, keepdims=True)


def expected_calibration_error(probs: np.ndarray, y_true: np.ndarray, n_bins: int = 10) -> float:
    """Compute Expected Calibration Error (ECE) over predicted confidences."""
    confidences = np.max(probs, axis=1)
    preds = np.argmax(probs, axis=1)
    accuracies = (preds == y_true).astype(np.float64)

    bins = np.linspace(0.0, 1.0, n_bins + 1)
    ece = 0.0
    n = len(y_true)
    for b_idx in range(n_bins):
        low, high = bins[b_idx], bins[b_idx + 1]
        mask = (confidences > low) & (confidences <= high) if b_idx > 0 else (confidences >= low) & (confidences <= high)
        if np.any(mask):
            bin_acc = float(np.mean(accuracies[mask]))
            bin_conf = float(np.mean(confidences[mask]))
            ece += (np.sum(mask) / n) * abs(bin_acc - bin_conf)
    return round(float(ece), 5)


def fit_temperature(probs: np.ndarray, y_true: np.ndarray) -> float:
    """Grid-search optimal scalar temperature minimizing validation cross-entropy."""
    eps = 1e-12
    best_t = 1.0
    best_nll = float("inf")

    for t in np.linspace(0.4, 3.5, 125):
        cal = apply_temperature_scaling(probs, float(t))
        nll = -float(np.mean(np.log(np.clip(cal[np.arange(len(y_true)), y_true], eps, 1.0))))
        if nll < best_nll:
            best_nll = nll
            best_t = float(t)

    return round(best_t, 4)


def compute_coverage_accuracy_curve(probs: np.ndarray, y_true: np.ndarray) -> list[dict]:
    """Evaluate selective accuracy vs coverage across confidence thresholds."""
    confidences = np.max(probs, axis=1)
    preds = np.argmax(probs, axis=1)
    rows = []
    for thresh in np.round(np.linspace(0.30, 0.90, 13), 2):
        kept = confidences >= thresh
        coverage = float(np.mean(kept))
        acc = float(np.mean(preds[kept] == y_true[kept])) if np.any(kept) else None
        rows.append(
            {
                "threshold": float(thresh),
                "coverage": round(coverage, 4),
                "selective_accuracy": round(acc, 4) if acc is not None else None,
            }
        )
    return rows


def _plot_reliability_and_coverage(
    raw_probs: np.ndarray,
    cal_probs: np.ndarray,
    y_true: np.ndarray,
    curve: list[dict],
    out_dir: Path,
) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    # Reliability diagram
    bins = np.linspace(0.0, 1.0, 11)
    centers = (bins[:-1] + bins[1:]) / 2.0

    def _bin_accs(p):
        conf = np.max(p, axis=1)
        acc = (np.argmax(p, axis=1) == y_true).astype(float)
        vals = []
        for i in range(10):
            m = (conf >= bins[i]) & (conf <= bins[i + 1])
            vals.append(float(np.mean(acc[m])) if np.any(m) else np.nan)
        return vals

    fig, ax = plt.subplots(figsize=(6, 5))
    ax.plot([0, 1], [0, 1], "k--", label="Perfect calibration")
    ax.plot(centers, _bin_accs(raw_probs), "o-", label="Uncalibrated")
    ax.plot(centers, _bin_accs(cal_probs), "s-", label="Temperature-scaled")
    ax.set_title("Reliability Diagram (Validation Set)")
    ax.set_xlabel("Confidence")
    ax.set_ylabel("Empirical Accuracy")
    ax.legend()
    fig.tight_layout()
    out_dir.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_dir / "reliability_diagram.png", dpi=150)
    plt.close(fig)

    # Coverage vs accuracy
    valid = [r for r in curve if r["selective_accuracy"] is not None]
    fig, ax = plt.subplots(figsize=(6, 4))
    ax.plot([r["coverage"] for r in valid], [r["selective_accuracy"] for r in valid], "o-", color="#0f766e")
    ax.set_title("Coverage vs Selective Accuracy Trade-off")
    ax.set_xlabel("Coverage (Fraction Graded)")
    ax.set_ylabel("Selective Accuracy")
    fig.tight_layout()
    fig.savefig(out_dir / "coverage_accuracy_curve.png", dpi=150)
    plt.close(fig)


def calibrate_validation(
    model_path: Path,
    val_csv: Path,
    cfg: dict,
    out_cal_path: Path,
) -> dict:
    """Fit temperature scaling on validation set and save calibration.json."""
    import tensorflow as tf

    model = tf.keras.models.load_model(model_path)
    val_df = pd.read_csv(val_csv)
    inputs = [preprocess_fundus_image(p, cfg=cfg, validate_fundus=False)[1] for p in val_df["image_path"]]
    probs = model.predict(np.stack(inputs, axis=0), batch_size=int(cfg["model"]["batch_size"]), verbose=0)
    y_true = val_df["diagnosis"].values

    temperature = fit_temperature(probs, y_true)
    cal_probs = apply_temperature_scaling(probs, temperature)
    ece_before = expected_calibration_error(probs, y_true)
    ece_after = expected_calibration_error(cal_probs, y_true)
    curve = compute_coverage_accuracy_curve(cal_probs, y_true)

    _plot_reliability_and_coverage(probs, cal_probs, y_true, curve, out_cal_path.parent)

    result = {
        "temperature": temperature,
        "ece_before": ece_before,
        "ece_after": ece_after,
        "abstention_confidence_threshold": float(cfg["calibration"]["abstention_confidence_threshold"]),
        "coverage_accuracy_curve": curve,
    }
    out_cal_path.parent.mkdir(parents=True, exist_ok=True)
    out_cal_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Fit temperature scaling on validation predictions.")
    parser.add_argument("--config", type=Path, default=None)
    parser.add_argument("--val-csv", type=Path, default=Path("data/splits/val.csv"))
    args = parser.parse_args()

    cfg = load_retinal_config(args.config)
    res = calibrate_validation(
        model_path=Path(cfg["artifacts"]["weights_path"]),
        val_csv=args.val_csv,
        cfg=cfg,
        out_cal_path=Path(cfg["artifacts"]["calibration_path"]),
    )
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
