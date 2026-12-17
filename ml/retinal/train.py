"""Two-stage EfficientNetB0 training script for DR grading with ablation support."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import matplotlib
import numpy as np
import pandas as pd
import tensorflow as tf
from sklearn.metrics import cohen_kappa_score
from sklearn.utils.class_weight import compute_class_weight

from ml.retinal.preprocessing import (
    build_train_augmentation,
    load_retinal_config,
    preprocess_fundus_image,
)

matplotlib.use("Agg")
import matplotlib.pyplot as plt


def set_global_seeds(seed: int) -> None:
    """Fix Python, NumPy, and TensorFlow seeds for reproducibility."""
    np.random.seed(seed)
    tf.random.set_seed(seed)


def build_retinal_model(
    cfg: dict,
    use_imagenet: bool = True,
    head_type: str | None = None,
) -> tuple[tf.keras.Model, tf.keras.Model]:
    """Build EfficientNetB0 transfer-learning model returning (full_model, backbone)."""
    input_size = int(cfg["image"]["input_size"])
    model_cfg = cfg["model"]
    resolved_head = head_type or model_cfg.get("head_type", "softmax")
    weights = "imagenet" if use_imagenet else None

    inputs = tf.keras.Input(shape=(input_size, input_size, 3), name="fundus_input")
    backbone = tf.keras.applications.EfficientNetB0(
        include_top=False,
        weights=weights,
        input_shape=(input_size, input_size, 3),
        pooling="avg",
    )
    backbone.trainable = False

    x = backbone(inputs, training=False)
    x = tf.keras.layers.Dropout(float(model_cfg["dropout_rate"]), name="head_dropout")(x)

    if resolved_head == "regression":
        outputs = tf.keras.layers.Dense(1, activation="linear", name="dr_regression")(x)
    else:
        # Output logits before softmax when needed; softmax applied here for standard inference
        outputs = tf.keras.layers.Dense(
            int(model_cfg["num_classes"]), activation="softmax", name="dr_probs"
        )(x)

    model = tf.keras.Model(inputs=inputs, outputs=outputs, name="diabcare_efficientnet_b0")
    return model, backbone


def _make_dataset(
    df: pd.DataFrame,
    cfg: dict,
    batch_size: int,
    training: bool,
    head_type: str,
) -> tf.data.Dataset:
    paths = df["image_path"].tolist()
    labels = df["diagnosis"].astype(np.float32 if head_type == "regression" else np.int32).tolist()

    def _py_load(path_tensor):
        path_str = path_tensor.numpy().decode("utf-8")
        _, model_arr = preprocess_fundus_image(path_str, cfg=cfg, validate_fundus=False)
        return model_arr

    def _tf_load(path_tensor, label):
        img = tf.py_function(_py_load, [path_tensor], tf.float32)
        size = int(cfg["image"]["input_size"])
        img.set_shape((size, size, 3))
        return img, label

    ds = tf.data.Dataset.from_tensor_slices((paths, labels))
    if training:
        ds = ds.shuffle(buffer_size=min(len(paths), 1000), seed=int(cfg["seed"]))
    ds = ds.map(_tf_load, num_parallel_calls=tf.data.AUTOTUNE)
    ds = ds.batch(batch_size)

    if training:
        aug = build_train_augmentation()
        ds = ds.map(lambda x, y: (aug(x, training=True), y), num_parallel_calls=tf.data.AUTOTUNE)

    return ds.prefetch(tf.data.AUTOTUNE)


def optimize_regression_thresholds(y_true: np.ndarray, y_pred_cont: np.ndarray) -> list[float]:
    """Coordinate-search 4 ordinal thresholds maximizing validation QWK."""
    thresholds = [0.5, 1.5, 2.5, 3.5]
    best_qwk = cohen_kappa_score(y_true, np.digitize(y_pred_cont, thresholds), weights="quadratic")

    for _ in range(3):
        for idx in range(4):
            low = 0.0 if idx == 0 else thresholds[idx - 1] + 0.05
            high = 4.0 if idx == 3 else thresholds[idx + 1] - 0.05
            for cand in np.linspace(low, high, 41):
                trial = list(thresholds)
                trial[idx] = float(cand)
                score = cohen_kappa_score(y_true, np.digitize(y_pred_cont, trial), weights="quadratic")
                if score > best_qwk:
                    best_qwk = score
                    thresholds = trial
    return [round(t, 4) for t in thresholds]


def _plot_training_curves(history_a: dict, history_b: dict, out_path: Path) -> None:
    loss = history_a.get("loss", []) + history_b.get("loss", [])
    val_loss = history_a.get("val_loss", []) + history_b.get("val_loss", [])

    fig, ax = plt.subplots(figsize=(7, 4))
    ax.plot(loss, label="Train Loss")
    ax.plot(val_loss, label="Validation Loss")
    if history_a.get("loss"):
        ax.axvline(len(history_a["loss"]) - 1, color="gray", linestyle="--", label="Stage B Unfreeze")
    ax.set_title("EfficientNetB0 Training & Validation Loss")
    ax.set_xlabel("Epoch")
    ax.set_ylabel("Loss")
    ax.legend()
    fig.tight_layout()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


def train_model(
    splits_dir: Path,
    cfg: dict,
    out_weights: Path,
    ablation_name: str = "baseline",
) -> Path:
    """Run Stage A (frozen base) and Stage B (top-layer fine-tuning) training."""
    set_global_seeds(int(cfg["seed"]))
    train_df = pd.read_csv(splits_dir / "train.csv")
    val_df = pd.read_csv(splits_dir / "val.csv")

    model_cfg = cfg["model"]
    head_type = model_cfg.get("head_type", "softmax")
    batch_size = int(model_cfg["batch_size"])

    train_ds = _make_dataset(train_df, cfg, batch_size, training=True, head_type=head_type)
    val_ds = _make_dataset(val_df, cfg, batch_size, training=False, head_type=head_type)

    model, backbone = build_retinal_model(cfg, use_imagenet=True, head_type=head_type)

    loss_fn = "mse" if head_type == "regression" else "sparse_categorical_crossentropy"
    metrics = ["mae"] if head_type == "regression" else ["accuracy"]

    class_weight_dict = None
    if head_type == "softmax" and model_cfg.get("use_class_weights", True):
        classes = np.unique(train_df["diagnosis"].values)
        weights = compute_class_weight(
            class_weight="balanced", classes=classes, y=train_df["diagnosis"].values
        )
        class_weight_dict = {int(c): float(w) for c, w in zip(classes, weights, strict=True)}

    out_weights.parent.mkdir(parents=True, exist_ok=True)
    callbacks = [
        tf.keras.callbacks.ModelCheckpoint(
            filepath=str(out_weights),
            monitor="val_loss",
            save_best_only=True,
            verbose=1,
        ),
        tf.keras.callbacks.EarlyStopping(
            monitor="val_loss",
            patience=int(model_cfg["early_stopping_patience"]),
            restore_best_weights=True,
        ),
        tf.keras.callbacks.ReduceLROnPlateau(
            monitor="val_loss",
            factor=0.5,
            patience=int(model_cfg["lr_reduce_patience"]),
            min_lr=1e-7,
        ),
    ]

    # Stage A: train classification/regression head with frozen ImageNet backbone
    model.compile(
        optimizer=tf.keras.optimizers.Adam(learning_rate=float(model_cfg["stage_a_lr"])),
        loss=loss_fn,
        metrics=metrics,
    )
    hist_a = model.fit(
        train_ds,
        validation_data=val_ds,
        epochs=int(model_cfg["stage_a_epochs"]),
        class_weight=class_weight_dict,
        callbacks=callbacks,
    )

    # Stage B: unfreeze top layers while keeping BatchNormalization layers frozen for stability
    backbone.trainable = True
    unfreeze_n = int(model_cfg["stage_b_unfreeze_top_n"])
    for layer in backbone.layers[:-unfreeze_n]:
        layer.trainable = False
    for layer in backbone.layers[-unfreeze_n:]:
        if isinstance(layer, tf.keras.layers.BatchNormalization):
            layer.trainable = False

    model.compile(
        optimizer=tf.keras.optimizers.Adam(learning_rate=float(model_cfg["stage_b_lr"])),
        loss=loss_fn,
        metrics=metrics,
    )
    hist_b = model.fit(
        train_ds,
        validation_data=val_ds,
        epochs=int(model_cfg["stage_b_epochs"]),
        class_weight=class_weight_dict,
        callbacks=callbacks,
    )

    _plot_training_curves(
        hist_a.history,
        hist_b.history,
        out_weights.parent / f"training_curves_{ablation_name}.png",
    )

    if head_type == "regression":
        best_model = tf.keras.models.load_model(out_weights)
        val_preds = best_model.predict(val_ds).reshape(-1)
        thresholds = optimize_regression_thresholds(val_df["diagnosis"].values, val_preds)
        thresh_path = Path(cfg["artifacts"]["regression_thresholds_path"])
        thresh_path.write_text(json.dumps({"thresholds": thresholds}, indent=2), encoding="utf-8")

    return out_weights


def main() -> None:
    parser = argparse.ArgumentParser(description="Train EfficientNetB0 retinal DR model.")
    parser.add_argument("--config", type=Path, default=None)
    parser.add_argument("--splits-dir", type=Path, default=Path("data/splits"))
    parser.add_argument("--no-clahe", action="store_true", help="Ablation: disable CLAHE.")
    parser.add_argument(
        "--head-type", choices=["softmax", "regression"], default=None, help="Ablation head type."
    )
    parser.add_argument("--ablation-name", type=str, default="baseline")
    args = parser.parse_args()

    cfg = load_retinal_config(args.config)
    if args.no_clahe:
        cfg["image"]["clahe_enabled"] = False
    if args.head_type:
        cfg["model"]["head_type"] = args.head_type

    out_weights = Path(cfg["artifacts"]["weights_path"])
    if args.ablation_name != "baseline":
        out_weights = out_weights.with_name(f"efficientnet_b0_{args.ablation_name}.keras")

    saved = train_model(args.splits_dir, cfg, out_weights, ablation_name=args.ablation_name)
    print(f"Saved best model checkpoint to {saved}")


if __name__ == "__main__":
    main()
