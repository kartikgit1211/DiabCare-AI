"""Export manually curated doctor prediction feedback to JSONL (never automatic retraining)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from app import create_app
from app.models.clinical import PredictionFeedback


def export_curated_feedback(out_path: Path) -> int:
    """Write only curated_for_export=True doctor feedback rows to a JSONL file."""
    rows = PredictionFeedback.query.filter_by(curated_for_export=True).all()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as handle:
        for r in rows:
            handle.write(
                json.dumps(
                    {
                        "feedback_id": r.id,
                        "retinal_prediction_id": r.retinal_prediction_id,
                        "original_grade": r.original_grade,
                        "corrected_grade": r.corrected_grade,
                        "comment": r.comment,
                        "created_at": r.created_at.isoformat(),
                    }
                )
                + "\n"
            )
    return len(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description="Export curated doctor prediction feedback.")
    parser.add_argument("--out", type=Path, default=Path("ml/artifacts/curated_feedback.jsonl"))
    args = parser.parse_args()
    app = create_app()
    with app.app_context():
        count = export_curated_feedback(args.out)
        print(f"Exported {count} curated feedback records to {args.out}")


if __name__ == "__main__":
    main()
