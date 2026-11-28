"""Format-only post-hoc audit. Never change retrieval or claim gold acceptance."""
import argparse
import json
import re
import unicodedata
from pathlib import Path

from app.course_evaluation.evaluator import (
    RetrieverEvaluator, SourceMap, read_json, select_questions, sha256,
)


def render_text(text):
    lines = []
    code = False
    table = False
    for raw in unicodedata.normalize("NFC", text).splitlines():
        line = raw.strip()
        if re.fullmatch(r"-{4,}", line):
            code = not code
            continue
        if re.fullmatch(r"\|={3,}", line) and not code:
            table = not table
            continue
        if not code:
            if re.fullmatch(r"\[(?:source(?:,.*?)?|(?:width|options|cols|role)=.*?)\]", line):
                continue
            line = re.sub(r"<<[^,<>\n]+,([^<>\n]+)>>", r"\1", line)
            line = re.sub(r"\[\[[^\]\n]+\]\]", "", line)
            line = re.sub(r"\(\(\([^\n]*?\)\)\)", "", line)
            line = re.sub(r"^={1,6}\s+", "", line)
            line = re.sub(r"^\.(?=[\u4e00-\u9fff])", "", line)
            line = re.sub(r"^(?:[-*•]\s+)", "", line)
            line = re.sub(r"`([^`\n]+)`", r"\1", line)
            line = re.sub(r"(?<![\w])\*([^*\n]+)\*(?![\w])", r"\1", line)
            line = re.sub(r"(?<![\w])_([^_\n]+)_(?![\w])", r"\1", line)
            if table:
                line = line.replace("|", "")
        if line:
            lines.append(line)
    return "\n".join(lines)


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def main():
    root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    dataset = root / "app/data/testset_zh.json"
    metadata = root / "app/evaluation/data/qa_metadata.json"
    source_map = root / "app/evaluation/data/source_to_pdf.json"
    config = read_json(args.run_dir / "config.json")
    for key, path in (("dataset_sha256", dataset), ("metadata_sha256", metadata),
                      ("source_map_sha256", source_map)):
        if sha256(path) != config[key]:
            raise ValueError(f"Historical input identity changed: {key}")
    selected, excluded = select_questions(
        read_json(dataset), read_json(metadata)["items"], diagnostic=True
    )
    selected = {q["question_id"]: q for q in selected}
    ids = config["selected_question_ids"]
    if set(ids) - selected.keys():
        raise ValueError("Question selection cannot be reproduced")
    evaluator = RetrieverEvaluator(
        SourceMap(read_json(source_map)),
        evidence_threshold=config["matching"]["evidence_trigram_threshold"],
        passage_min_chars=config["matching"]["substantial_passage_min_chars"],
        passage_min_coverage=config["matching"]["substantial_passage_min_ratio"],
    )
    review = []
    for qid in ids:
        q = selected[qid]
        review.append({
            "question_id": qid, "question": q["question"],
            "answer": q["item"]["answer"], "review_status": "human_pending",
            "human_reviewed": False,
            "rendered_evidence": [
                {"source": e["source"], "text": render_text(e["text"])}
                for e in q["item"]["relevant_chunks"]
            ],
            "required_review": [
                "Answer facts and applicability actually supported by source?",
                "Example value confused with default or universal requirement?",
                "Annotate minimum supporting span and critical identifiers.",
                "Evidence needs one or multiple chunks? Record all required spans.",
            ],
        })
    write_json(args.output / "manual_review_queue.json", review)
    metrics, changes = {}, {}
    for mode in config["modes"]:
        rows = read_json(args.run_dir / f"{mode}_results.json")
        if [r["question_id"] for r in rows] != ids:
            raise ValueError("Saved ranking question order differs")
        new_rows, changed = [], []
        for row in rows:
            gold = selected[row["question_id"]]["item"]["relevant_chunks"]
            hits = []
            for hit in row["top5"]:
                sources = {m["actual_source"] for m in hit["evidence_matches"]}
                if len(sources) != 1:
                    raise ValueError("Saved hit does not have an unambiguous actual source")
                result = {
                    "text": render_text(hit["text"]),
                    "metadata": {"source": next(iter(sources))},
                }
                matches = [
                    evaluator.evidence_match(
                        result, {"source": e["source"], "text": render_text(e["text"])}
                    )
                    for e in gold
                ]
                hits.append({**hit, "legacy_relevant": hit["relevant"],
                             "format_only_relevant": any(m["relevant"] for m in matches),
                             "format_only_matches": matches})
            first = next((h["rank"] for h in hits if h["format_only_relevant"]), None)
            new = {**row, "legacy_first_hit_rank": row["first_hit_rank"],
                   "first_hit_rank": first, "top5": hits}
            new_rows.append(new)
            if first != row["first_hit_rank"]:
                changed.append({
                    "question_id": row["question_id"], "question": row["question"],
                    "legacy_rank": row["first_hit_rank"], "format_only_rank": first,
                    "human_reviewed": False,
                })
        # Archived latency is excluded: this audit does not execute retrieval.
        summary = evaluator.summarize(new_rows)
        summary.pop("mean_latency_ms")
        metrics[mode] = summary
        changes[mode] = changed
        write_json(args.output / f"{mode}_format_audit.json", new_rows)
    write_json(args.output / "format_only_metrics.json", metrics)
    write_json(args.output / "changed_labels_pending_review.json", changes)
    write_json(args.output / "config.json", {
        "protocol": "format_only_posthoc_audit_v1",
        "historical_run": str(args.run_dir.resolve()),
        "historical_config_sha256": sha256(args.run_dir / "config.json"),
        "script_sha256": sha256(Path(__file__)),
        "thresholds": config["matching"],
        "retrieval_executed": False, "original_rankings_changed": False,
        "human_reviewed": 0, "formal_acceptance": False,
        "limitations": [
            "Designed after inspecting failures; not an independent test result.",
            "Only isolates rendering syntax; retains legacy lexical scoring weaknesses.",
            "Does not repair cross-chunk spans or question-specific relevance.",
            "Do not attribute any score change to retrieval improvement.",
        ],
    })
    print(json.dumps({"metrics": metrics,
                      "changed_questions": {k: len(v) for k, v in changes.items()}},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
