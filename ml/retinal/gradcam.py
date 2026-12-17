"""Grad-CAM visual explanation helper for retinal DR models."""

from __future__ import annotations

from typing import TYPE_CHECKING

import cv2
import numpy as np

if TYPE_CHECKING:
    import tensorflow as tf


def _find_backbone_and_conv_layer(model: tf.keras.Model) -> tuple[tf.keras.Model | None, str]:
    """Locate the target 4D conv layer either on the top-level model or nested backbone."""
    import tensorflow as tf
    # Check nested EfficientNet/backbone submodel first
    for layer in model.layers:
        if isinstance(layer, tf.keras.Model):
            for sub in reversed(layer.layers):
                if isinstance(sub, (tf.keras.layers.Conv2D, tf.keras.layers.DepthwiseConv2D)):
                    return layer, sub.name
                try:
                    shape = sub.output_shape
                except Exception:
                    shape = None
                if isinstance(shape, tuple) and len(shape) == 4:
                    return layer, sub.name

    for layer in reversed(model.layers):
        if isinstance(layer, (tf.keras.layers.Conv2D, tf.keras.layers.DepthwiseConv2D)):
            return None, layer.name
        try:
            shape = layer.output_shape
        except Exception:
            shape = None
        if isinstance(shape, tuple) and len(shape) == 4:
            return None, layer.name

    raise ValueError("No 4D convolutional layer found in model for Grad-CAM.")


def generate_gradcam_overlay(
    model: tf.keras.Model,
    model_input: np.ndarray,
    display_rgb_uint8: np.ndarray,
    class_index: int | None = None,
    alpha: float = 0.40,
) -> tuple[np.ndarray, np.ndarray]:
    """
    Compute Grad-CAM heatmap and overlay onto display_rgb_uint8.

    Note: Grad-CAM is an explanatory attention visualization, NOT lesion detection.
    """
    import tensorflow as tf

    batch_input = np.expand_dims(model_input.astype(np.float32), axis=0)
    backbone, conv_name = _find_backbone_and_conv_layer(model)

    if backbone is not None:
        # Build sub-model splitting at the nested backbone's last conv layer
        backbone_extractor = tf.keras.Model(
            inputs=backbone.inputs,
            outputs=[backbone.get_layer(conv_name).output, backbone.output],
        )
        backbone_idx = model.layers.index(backbone)
        tail_layers = model.layers[backbone_idx + 1 :]

        with tf.GradientTape() as tape:
            x = tf.cast(batch_input, tf.float32)
            for layer in model.layers[:backbone_idx]:
                if isinstance(layer, tf.keras.layers.InputLayer):
                    continue
                x = layer(x)
            conv_outputs, feat = backbone_extractor(x, training=False)
            tape.watch(conv_outputs)
            out = feat
            for layer in tail_layers:
                out = layer(out, training=False)

            if out.shape[-1] == 1:
                target_score = out[:, 0]
            else:
                idx = int(tf.argmax(out[0])) if class_index is None else int(class_index)
                target_score = out[:, idx]
    else:
        grad_model = tf.keras.Model(
            inputs=model.inputs,
            outputs=[model.get_layer(conv_name).output, model.output],
        )
        with tf.GradientTape() as tape:
            conv_outputs, out = grad_model(batch_input, training=False)
            tape.watch(conv_outputs)
            if out.shape[-1] == 1:
                target_score = out[:, 0]
            else:
                idx = int(tf.argmax(out[0])) if class_index is None else int(class_index)
                target_score = out[:, idx]

    grads = tape.gradient(target_score, conv_outputs)
    if grads is None:
        heatmap = np.zeros(display_rgb_uint8.shape[:2], dtype=np.float32)
    else:
        pooled_grads = tf.reduce_mean(grads, axis=(0, 1, 2))
        conv_map = conv_outputs[0]
        cam = tf.reduce_sum(conv_map * pooled_grads, axis=-1)
        cam = tf.maximum(cam, 0.0)
        max_val = float(tf.reduce_max(cam))
        heatmap = (cam / max_val).numpy() if max_val > 1e-8 else np.zeros(cam.shape, dtype=np.float32)

    heatmap_resized = cv2.resize(
        heatmap.astype(np.float32),
        (display_rgb_uint8.shape[1], display_rgb_uint8.shape[0]),
    )
    heatmap_uint8 = np.uint8(255 * np.clip(heatmap_resized, 0.0, 1.0))
    colored_bgr = cv2.applyColorMap(heatmap_uint8, cv2.COLORMAP_JET)
    colored_rgb = cv2.cvtColor(colored_bgr, cv2.COLOR_BGR2RGB)

    overlay = cv2.addWeighted(display_rgb_uint8, 1.0 - alpha, colored_rgb, alpha, 0.0)
    return heatmap_resized, np.ascontiguousarray(overlay, dtype=np.uint8)
