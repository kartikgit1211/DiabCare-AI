"""Extraction benchmark across anonymized sample reports with ground-truth JSON."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

from blood_analysis.ocr import run_ocr_with_boxes
from blood_analysis.parameter_extractor import extract_report_parameters
from blood_analysis.pdf_extractor import extract_pdf_content
from ml.retinal.preprocessing import strip_exif_and_decode


def run_benchmark(samples_dir: Path, out_dir: Path) -> dict:
    """
    Evaluate PDF/OCR extraction against <stem>.ground_truth.json files.

    If samples_dir is missing or empty, reports honestly without inventing reports.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    if not samples_dir.exists():
        summary = {
            "status": "no_samples",
            "message": f"Sample directory '{samples_dir}' does not exist; 0 reports evaluated.",
            "reports_evaluated": 0,
        }
        (out_dir / "benchmark_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
        return summary

    gt_files = sorted(samples_dir.glob("*.ground_truth.json"))
    if not gt_files:
        summary = {
            "status": "empty_folder",
            "message": f"No '*.ground_truth.json' files found in '{samples_dir}'; 0 reports evaluated.",
            "reports_evaluated": 0,
        }
        (out_dir / "benchmark_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
        return summary

    per_param_totals: dict[str, list[int]] = {}
    per_format_totals: dict[str, list[int]] = {}
    error_rows: list[dict] = []

    for gt_path in gt_files:
        stem = gt_path.name.replace(".ground_truth.json", "")
        gt_data = json.loads(gt_path.read_text(encoding="utf-8"))
        lab_format = gt_data.get("lab_format", "unknown")

        report_file = None
        for ext in (".pdf", ".png", ".jpg", ".jpeg"):
            cand = samples_dir / f"{stem}{ext}"
            if cand.exists():
                report_file = cand
                break
        if report_file is None:
            continue

        if report_file.suffix.lower() == ".pdf":
            pdf_res = extract_pdf_content(report_file)
            ocr_pages = (
                [run_ocr_with_boxes(pg).lines for pg in pdf_res.rasterized_pages_rgb]
                if pdf_res.is_scanned
                else []
            )
            extracted = extract_report_parameters(
                digital_lines=pdf_res.lines, tables=pdf_res.tables, ocr_lines_by_page=ocr_pages
            )
        else:
            rgb = strip_exif_and_decode(report_file.read_bytes())
            ocr_res = run_ocr_with_boxes(rgb)
            extracted = extract_report_parameters(ocr_lines_by_page=[ocr_res.lines])

        pred_map = {p.param_key: p.extracted_value for p in extracted.parameters}
        for key, expected_val in gt_data.get("parameters", {}).items():
            pred_val = pred_map.get(key)
            matched = pred_val is not None and abs(float(pred_val) - float(expected_val)) <= 0.05
            per_param_totals.setdefault(key, [0, 0])
            per_param_totals[key][1] += 1
            per_format_totals.setdefault(lab_format, [0, 0])
            per_format_totals[lab_format][1] += 1
            if matched:
                per_param_totals[key][0] += 1
                per_format_totals[lab_format][0] += 1
            else:
                error_rows.append(
                    {
                        "report": report_file.name,
                        "lab_format": lab_format,
                        "parameter": key,
                        "expected": expected_val,
                        "extracted": pred_val,
                    }
                )

    errors_csv = out_dir / "benchmark_errors.csv"
    with errors_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=["report", "lab_format", "parameter", "expected", "extracted"]
        )
        writer.writeheader()
        writer.writerows(error_rows)

    summary = {
        "status": "completed",
        "reports_evaluated": len(gt_files),
        "accuracy_by_parameter": {
            k: round(v[0] / v[1], 4) if v[1] else 0.0 for k, v in per_param_totals.items()
        },
        "accuracy_by_lab_format": {
            k: round(v[0] / v[1], 4) if v[1] else 0.0 for k, v in per_format_totals.items()
        },
        "total_errors": len(error_rows),
        "errors_csv": str(errors_csv),
    }
    (out_dir / "benchmark_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark blood report extraction accuracy.")
    parser.add_argument("--samples-dir", type=Path, default=Path("data/sample_reports"))
    parser.add_argument("--out-dir", type=Path, default=Path("blood_analysis/benchmark_out"))
    args = parser.parse_args()
    print(json.dumps(run_benchmark(args.samples_dir, args.out_dir), indent=2))


if __name__ == "__main__":
    main()
