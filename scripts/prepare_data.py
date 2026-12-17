"""Prepare APTOS 2019 (and optional IDRiD external validation) splits with pHash deduplication."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import imagehash
import matplotlib
import pandas as pd
from PIL import Image
from sklearn.model_selection import train_test_split

matplotlib.use("Agg")
import matplotlib.pyplot as plt


def _resolve_aptos_image(images_dir: Path, id_code: str) -> Path | None:
    for ext in (".png", ".jpg", ".jpeg"):
        candidate = images_dir / f"{id_code}{ext}"
        if candidate.exists():
            return candidate
    return None


def _compute_phash(image_path: Path) -> imagehash.ImageHash:
    with Image.open(image_path) as img:
        return imagehash.phash(img.convert("RGB"))


def deduplicate_by_phash(
    df: pd.DataFrame, max_hamming_distance: int = 4
) -> tuple[pd.DataFrame, int]:
    """Keep one representative per perceptual-hash cluster to prevent train/test leakage."""
    kept_rows = []
    seen_hashes: list[imagehash.ImageHash] = []
    removed_count = 0

    for row in df.itertuples(index=False):
        ph = _compute_phash(Path(row.image_path))
        if any((ph - prev) <= max_hamming_distance for prev in seen_hashes):
            removed_count += 1
            continue
        seen_hashes.append(ph)
        kept_rows.append(row._asdict())

    return pd.DataFrame(kept_rows), removed_count


def _collect_image_stats(df: pd.DataFrame) -> dict:
    widths, heights = [], []
    for path_str in df["image_path"]:
        with Image.open(path_str) as img:
            w, h = img.size
            widths.append(w)
            heights.append(h)
    return {
        "count": len(df),
        "class_distribution": {str(k): int(v) for k, v in df["diagnosis"].value_counts().sort_index().items()},
        "width_min_max": [int(min(widths)), int(max(widths))] if widths else [0, 0],
        "height_min_max": [int(min(heights)), int(max(heights))] if heights else [0, 0],
    }


def _save_class_distribution_plot(df: pd.DataFrame, out_path: Path) -> None:
    counts = df["diagnosis"].value_counts().sort_index()
    fig, ax = plt.subplots(figsize=(7, 4))
    ax.bar([str(i) for i in counts.index], counts.values, color="#0f766e")
    ax.set_title("APTOS 2019 Class Distribution (After Deduplication)")
    ax.set_xlabel("ICDR Grade (0=No DR, 4=PDR)")
    ax.set_ylabel("Image Count")
    fig.tight_layout()
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


def prepare_aptos_splits(
    aptos_dir: Path,
    out_dir: Path,
    seed: int = 42,
    phash_threshold: int = 4,
) -> dict:
    """Load APTOS CSV, deduplicate via pHash, and write stratified 70/15/15 splits."""
    csv_path = aptos_dir / "train.csv"
    images_dir = aptos_dir / "train_images"
    if not csv_path.exists() or not images_dir.exists():
        raise FileNotFoundError(
            f"Expected train.csv and train_images/ inside {aptos_dir}. "
            "See docs/DATA_SOURCES.md for manual/Kaggle download instructions."
        )

    raw_df = pd.read_csv(csv_path)
    records = []
    for row in raw_df.itertuples(index=False):
        img_path = _resolve_aptos_image(images_dir, str(row.id_code))
        if img_path is not None:
            records.append(
                {
                    "id_code": str(row.id_code),
                    "diagnosis": int(row.diagnosis),
                    "image_path": str(img_path.resolve()),
                }
            )
    df = pd.DataFrame(records)
    if df.empty:
        raise ValueError("No matching APTOS image files were found.")

    dedup_df, duplicates_removed = deduplicate_by_phash(df, max_hamming_distance=phash_threshold)

    train_df, temp_df = train_test_split(
        dedup_df, test_size=0.30, stratify=dedup_df["diagnosis"], random_state=seed
    )
    val_df, test_df = train_test_split(
        temp_df, test_size=0.50, stratify=temp_df["diagnosis"], random_state=seed
    )

    out_dir.mkdir(parents=True, exist_ok=True)
    train_df.to_csv(out_dir / "train.csv", index=False)
    val_df.to_csv(out_dir / "val.csv", index=False)
    test_df.to_csv(out_dir / "test.csv", index=False)
    _save_class_distribution_plot(dedup_df, out_dir / "aptos_class_distribution.png")

    summary = {
        "seed": seed,
        "phash_threshold": phash_threshold,
        "raw_count": len(df),
        "duplicates_removed": int(duplicates_removed),
        "deduplicated_stats": _collect_image_stats(dedup_df),
        "split_counts": {
            "train": len(train_df),
            "val": len(val_df),
            "test": len(test_df),
        },
    }
    (out_dir / "data_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def prepare_idrid_external(idrid_dir: Path, out_dir: Path) -> Path:
    """Create a clean CSV manifest for IDRiD external validation (no retraining)."""
    # Standard IEEE DataPort Disease Grading folder structure
    labels_candidates = list(idrid_dir.rglob("*Training*.csv")) + list(idrid_dir.rglob("*Testing*.csv"))
    if not labels_candidates:
        raise FileNotFoundError(
            f"Could not find IDRiD grading CSV labels under {idrid_dir}. "
            "See docs/DATA_SOURCES.md for download steps."
        )

    rows = []
    all_images = {p.stem: p for p in idrid_dir.rglob("*.jpg")}
    for csv_file in labels_candidates:
        part_df = pd.read_csv(csv_file)
        name_col = part_df.columns[0]
        grade_col = part_df.columns[1]
        for row in part_df.itertuples(index=False):
            img_id = str(getattr(row, name_col)).strip()
            if img_id in all_images:
                rows.append(
                    {
                        "id_code": img_id,
                        "diagnosis": int(getattr(row, grade_col)),
                        "image_path": str(all_images[img_id].resolve()),
                    }
                )

    out_dir.mkdir(parents=True, exist_ok=True)
    out_csv = out_dir / "idrid_external.csv"
    pd.DataFrame(rows).to_csv(out_csv, index=False)
    return out_csv


def main() -> None:
    parser = argparse.ArgumentParser(description="Prepare deduplicated APTOS/IDRiD splits.")
    parser.add_argument("--aptos-dir", type=Path, default=Path("data/raw/aptos2019"))
    parser.add_argument("--idrid-dir", type=Path, default=None)
    parser.add_argument("--out-dir", type=Path, default=Path("data/splits"))
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    summary = prepare_aptos_splits(args.aptos_dir, args.out_dir, seed=args.seed)
    print("APTOS split summary:", json.dumps(summary, indent=2))
    if args.idrid_dir is not None:
        idrid_csv = prepare_idrid_external(args.idrid_dir, args.out_dir)
        print("IDRiD external manifest written to:", idrid_csv)


if __name__ == "__main__":
    main()
