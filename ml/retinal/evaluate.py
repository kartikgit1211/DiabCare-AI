"""Held-out internal & external DR evaluation generating metrics.json and plots."""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

import matplotlib
import numpy as np
import pandas as pd
import tensorflow as tf
from sklearn.metrics import (
    accuracy_score,
    cohen_kappa_score,
    confusion_matrix,
    f1_score,
    precision_recall_fscore_support,
    roc_auc_score,
)

from ml.retinal.preprocessing import load_retinal_config, preprocess_fundus_image

matplotlib.use("Agg")
import matplotlib.pyplot as plt


def _predict_dataframe(
    model: tf.keras.Model,
    df: pd.DataFrame,
    cfg: dict,
    regression_thresholds: list[float] | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Run deterministic inference over a manifest DataFrame."""
    inputs = []
    for path_str in df["image_path"]:
        _, arr = preprocess_fundus_image(path_str, cfg=cfg, validate_fundus=False)
        inputs.append(arr)
    batch = np.stack(inputs, axis=0)
    raw_out = model.predict(batch, batch_size=int(cfg["model"]["batch_size"]), verbose=0)

    if raw_out.shape[-1] == 1:
        cont = raw_out.reshape(-1)
        thresh = regression_thresholds or [0.5, 1.5, 2.5, 3.5]
        preds = np.digitize(cont, thresh)
        # Convert distance from grade 2 threshold into a monotonic referable score
        referable_scores = 1.0 / (1.0 + np.exp(-(cont - thresh[1])))
        probs = np.zeros((len(preds), 5), dtype=np.float32)
        probs[np.arange(len(preds)), preds] = 1.0
        return preds, probs, referable_scores

    probs = raw_out
    preds = np.argmax(probs, axis=1)
    referable_scores = np.sum(probs[:, 2:], axis=1)
    return preds, probs, referable_scores


def _one_vs_rest_sens_spec(y_true: np.ndarray, y_pred: np.ndarray, num_classes: int = 5) -> dict:
    results = {}
    for cls in range(num_classes):
        tp = int(np.sum((y_true == cls) & (y_pred == cls)))
        fn = int(np.sum((y_true == cls) & (y_pred != cls)))
        tn = int(np.sum((y_true != cls) & (y_pred != cls)))
        fp = int(np.sum((y_true != cls) & (y_pred == cls)))
        sens = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        spec = tn / (tn + fp) if (tn + fp) > 0 else 0.0
        results[str(cls)] = {
            "sensitivity": round(float(sens), 4),
            "specificity": round(float(spec), 4),
        }
    return results


def _referable_dr_metrics(y_true: np.ndarray, referable_scores: np.ndarray) -> dict:
    y_bin = (y_true >= 2).astype(int)
    pred_bin = (referable_scores >= 0.5).astype(int)
    tp = int(np.sum((y_bin == 1) & (pred_bin == 1)))
    fn = int(np.sum((y_bin == 1) & (pred_bin == 0)))
    tn = int(np.sum((y_bin == 0) & (pred_bin == 0)))
    fp = int(np.sum((y_bin == 0) & (pred_bin == 1)))

    sens = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    spec = tn / (tn + fp) if (tn + fp) > 0 else 0.0
    auc = float(roc_auc_score(y_bin, referable_scores)) if len(np.unique(y_bin)) > 1 else None
    return {
        "sensitivity": round(float(sens), 4),
        "specificity": round(float(spec), 4),
        "auc": round(auc, 4) if auc is not None else None,
    }


def _bootstrap_ci(
    y_true: np.ndarray,
    y_pred: np.ndarray,
    referable_scores: np.ndarray,
    n_bootstrap: int = 1000,
    seed: int = 42,
) -> dict:
    rng = np.random.default_rng(seed)
    n = len(y_true)
    accs, macro_f1s, qwks, ref_aucs = [], [], [], []

    for _ in range(n_bootstrap):
        idx = rng.integers(0, n, size=n)
        yt = y_true[idx]
        yp = y_pred[idx]
        rs = referable_scores[idx]
        accs.append(accuracy_score(yt, yp))
        macro_f1s.append(f1_score(yt, yp, average="macro", zero_division=0))
        qwks.append(cohen_kappa_score(yt, yp, weights="quadratic"))
        yb = (yt >= 2).astype(int)
        if len(np.unique(yb)) > 1:
            ref_aucs.append(roc_auc_score(yb, rs))

    def _bounds(vals: list[float]) -> list[float] | None:
        if not vals:
            return None
        return [round(float(np.percentile(vals, 2.5)), 4), round(float(np.percentile(vals, 97.5)), 4)]

    return {
        "accuracy_95_ci": _bounds(accs),
        "macro_f1_95_ci": _bounds(macro_f1s),
        "qwk_95_ci": _bounds(qwks),
        "referable_auc_95_ci": _bounds(ref_aucs),
        "n_bootstrap": n_bootstrap,
    }


def _save_confusion_matrix(y_true: np.ndarray, y_pred: np.ndarray, out_path: Path, title: str) -> None:
    cm = confusion_matrix(y_true, y_pred, labels=[0, 1, 2, 3, 4])
    fig, ax = plt.subplots(figsize=(6, 5))
    im = ax.imshow(cm, cmap="Blues")
    ax.figure.colorbar(im, ax=ax)
    ax.set(
        xticks=np.arange(5),
        yticks=np.arange(5),
        xticklabels=["0", "1", "2", "3", "4"],
        yticklabels=["0", "1", "2", "3", "4"],
        title=title,
        ylabel="True Grade",
        xlabel="Predicted Grade",
    )
    thresh = cm.max() / 2.0 if cm.size else 0
    for i in range(cm.shape[0]):
        for j in range(cm.shape[1]):
            ax.text(
                j,
                i,
                str(cm[i, j]),
                ha="center",
                va="center",
                color="white" if cm[i, j] > thresh else "black",
            )
    fig.tight_layout()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


def compute_suite_metrics(
    y_true: np.ndarray,
    y_pred: np.ndarray,
    referable_scores: np.ndarray,
    n_bootstrap: int = 1000,
    seed: int = 42,
) -> dict:
    """Compute full Phase 2 evaluation dictionary for a split."""
    prec, rec, f1, support = precision_recall_fscore_support(
        y_true, y_pred, labels=[0, 1, 2, 3, 4], zero_division=0
    )
    per_class = {}
    ovr = _one_vs_rest_sens_spec(y_true, y_pred)
    for idx in range(5):
        per_class[str(idx)] = {
            "precision": round(float(prec[idx]), 4),
            "recall": round(float(rec[idx]), 4),
            "f1": round(float(f1[idx]), 4),
            "support": int(support[idx]),
            **ovr[str(idx)],
        }

    return {
        "n_samples": len(y_true),
        "accuracy": round(float(accuracy_score(y_true, y_pred)), 4),
        "macro_f1": round(float(f1_score(y_true, y_pred, average="macro", zero_division=0)), 4),
        "quadratic_weighted_kappa": round(
            float(cohen_kappa_score(y_true, y_pred, weights="quadratic")), 4
        ),
        "per_class": per_class,
        "referable_dr": _referable_dr_metrics(y_true, referable_scores),
        "bootstrap_ci": _bootstrap_ci(
            y_true, y_pred, referable_scores, n_bootstrap=n_bootstrap, seed=seed
        ),
    }


def evaluate_model(
    model_path: Path,
    test_csv: Path,
    cfg: dict,
    out_metrics_path: Path,
    external_csv: Path | None = None,
    n_bootstrap: int = 1000,
) -> dict:
    """Evaluate trained model on internal test set and optional external IDRiD set."""
    model = tf.keras.models.load_model(model_path)
    reg_thresh = None
    thresh_path = Path(cfg["artifacts"]["regression_thresholds_path"])
    if thresh_path.exists():
        reg_thresh = json.loads(thresh_path.read_text(encoding="utf-8")).get("thresholds")

    test_df = pd.read_csv(test_csv)
    y_true = test_df["diagnosis"].values
    y_pred, _, ref_scores = _predict_dataframe(model, test_df, cfg, regression_thresholds=reg_thresh)
    internal_metrics = compute_suite_metrics(
        y_true, y_pred, ref_scores, n_bootstrap=n_bootstrap, seed=int(cfg["seed"])
    )
    _save_confusion_matrix(
        y_true,
        y_pred,
        out_metrics_path.parent / "confusion_matrix_aptos_test.png",
        "APTOS Held-Out Test Confusion Matrix",
    )

    payload: dict = {
        "model_path": str(model_path),
        "evaluated_at": datetime.now(UTC).isoformat(),
        "input_size": int(cfg["image"]["input_size"]),
        "clahe_enabled": bool(cfg["image"]["clahe_enabled"]),
        "internal_test": internal_metrics,
    }

    if external_csv is not None and external_csv.exists():
        ext_df = pd.read_csv(external_csv)
        ext_true = ext_df["diagnosis"].values
        ext_pred, _, ext_ref = _predict_dataframe(model, ext_df, cfg, regression_thresholds=reg_thresh)
        ext_metrics = compute_suite_metrics(
            ext_true, ext_pred, ext_ref, n_bootstrap=n_bootstrap, seed=int(cfg["seed"])
        )
        _save_confusion_matrix(
            ext_true,
            ext_pred,
            out_metrics_path.parent / "confusion_matrix_idrid_external.png",
            "IDRiD External Validation Confusion Matrix (Zero Retraining)",
        )
        payload["external_validation"] = {
            "dataset": "IDRiD (Disease Grading, external only — zero retraining)",
            "metrics": ext_metrics,
            "qwk_drop_from_internal": round(
                internal_metrics["quadratic_weighted_kappa"] - ext_metrics["quadratic_weighted_kappa"],
                4,
            ),
            "domain_shift_notes": (
                "Performance drop on IDRiD typically reflects camera optics differences (Kowa VX-10 alpha), "
                "grading protocol variations, and smaller sample distribution shifts vs APTOS."
            ),
        }

    out_metrics_path.parent.mkdir(parents=True, exist_ok=True)
    out_metrics_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate retinal DR model and write metrics.json.")
    parser.add_argument("--config", type=Path, default=None)
    parser.add_argument("--test-csv", type=Path, default=Path("data/splits/test.csv"))
    parser.add_argument("--external-csv", type=Path, default=Path("data/splits/idrid_external.csv"))
    parser.add_argument("--bootstrap", type=int, default=1000)
    args = parser.parse_args()

    cfg = load_retinal_config(args.config)
    result = evaluate_model(
        model_path=Path(cfg["artifacts"]["weights_path"]),
        test_csv=args.test_csv,
        cfg=cfg,
        out_metrics_path=Path(cfg["artifacts"]["metrics_path"]),
        external_csv=args.external_csv if args.external_csv.exists() else None,
        n_bootstrap=args.bootstrap,
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
