"""Failure analysis: most confident errors, confused grade pairs, and quality correlations."""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd
import tensorflow as tf

from ml.retinal.preprocessing import load_retinal_config, preprocess_fundus_image
from ml.retinal.quality import assess_image_quality


def analyze_failures(
    model_path: Path,
    eval_csv: Path,
    cfg: dict,
    out_md: Path,
    top_k: int = 10,
) -> Path:
    """Analyze misclassifications on an evaluation CSV and write a markdown report."""
    model = tf.keras.models.load_model(model_path)
    df = pd.read_csv(eval_csv)

    records = []
    for row in df.itertuples(index=False):
        display_rgb, arr = preprocess_fundus_image(row.image_path, cfg=cfg, validate_fundus=False)
        q = assess_image_quality(display_rgb, cfg)
        probs = model.predict(np.expand_dims(arr, axis=0), verbose=0)[0]
        pred = int(np.argmax(probs))
        conf = float(np.max(probs))
        records.append(
            {
                "id_code": row.id_code,
                "true": int(row.diagnosis),
                "pred": pred,
                "confidence": conf,
                "correct": pred == int(row.diagnosis),
                "quality_score": q.quality_score,
                "laplacian_var": q.laplacian_var,
                "mean_brightness": q.mean_brightness,
            }
        )

    res_df = pd.DataFrame(records)
    errors_df = res_df[~res_df["correct"]].sort_values("confidence", ascending=False)
    confused_pairs = Counter(
        zip(errors_df["true"].tolist(), errors_df["pred"].tolist(), strict=True)
    ).most_common(10)

    lines = [
        "# Retinal DR Model — Failure Analysis",
        "",
        f"- **Evaluated samples:** {len(res_df)}",
        f"- **Misclassified samples:** {len(errors_df)}",
        "",
        "## Most Commonly Confused Grade Pairs (True -> Predicted)",
    ]
    for (yt, yp), count in confused_pairs:
        lines.append(f"- Grade {yt} -> Grade {yp}: **{count}** cases")

    lines.extend(["", f"## Top {top_k} Most Confident Wrong Predictions"])
    for row in errors_df.head(top_k).itertuples(index=False):
        lines.append(
            f"- `{row.id_code}`: True={row.true}, Pred={row.pred}, Conf={row.confidence:.3f}, "
            f"Quality={row.quality_score:.2f} (BlurVar={row.laplacian_var}, Bright={row.mean_brightness})"
        )

    if not errors_df.empty and not res_df[res_df["correct"]].empty:
        lines.extend(
            [
                "",
                "## Image Quality Comparison (Errors vs Correct)",
                f"- Mean quality score (correct): {res_df[res_df['correct']]['quality_score'].mean():.3f}",
                f"- Mean quality score (errors): {errors_df['quality_score'].mean():.3f}",
            ]
        )

    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_md


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate retinal model failure analysis report.")
    parser.add_argument("--config", type=Path, default=None)
    parser.add_argument("--eval-csv", type=Path, default=Path("data/splits/test.csv"))
    parser.add_argument("--out-md", type=Path, default=Path("ml/artifacts/failure_analysis.md"))
    args = parser.parse_args()

    cfg = load_retinal_config(args.config)
    out = analyze_failures(
        model_path=Path(cfg["artifacts"]["weights_path"]),
        eval_csv=args.eval_csv,
        cfg=cfg,
        out_md=args.out_md,
    )
    print(f"Failure analysis written to {out}")


if __name__ == "__main__":
    main()
