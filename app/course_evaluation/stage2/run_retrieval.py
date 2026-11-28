"""Stage-2 retrieval only. Never initializes or calls any generative LLM."""
import argparse
import sys
import time
from collections import Counter
from pathlib import Path

# 支持在 IDE 中直接运行本文件，也支持 python -m 方式。
if __package__ in (None, ""):
    # 直接运行时移除脚本目录，避免本目录 statistics.py 遮蔽标准库。
    script_dir = Path(__file__).resolve().parent
    sys.path[:] = [entry for entry in sys.path
                   if Path(entry).resolve() != script_dir]
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    __package__ = "app.course_evaluation.stage2"

from .common import ROOT, WORK, read, write, digest
from .run_baseline import LocalRetriever
from app.course_evaluation.evaluator import SourceMap, RetrieverEvaluator
from app.course_evaluation.audit_rendering import render_text

METHODS = {
    "R1": ("fixed", "faiss"),
    "R2": ("structured", "faiss"),
    "R3": ("structured", "bm25"),
    "R4": ("structured", "hybrid"),
    "R5": ("structured", "rerank"),
    "R6": ("fixed", "bm25"),
}


def select(data, metadata):
    if len(data) != len(metadata):
        raise ValueError("QA/metadata counts differ")
    eligible, excluded = [], []
    seen = set()
    for qa, meta in zip(data, metadata):
        qid = meta["question_id"]
        if qid in seen:
            raise ValueError("Duplicate question ID")
        seen.add(qid)
        if any(qa[key] != meta[key] for key in ("question", "answer", "relevant_chunks")):
            raise ValueError("QA/metadata association differs")
        reasons = []
        if meta["question_type"] != "normal":
            reasons.append("boundary_or_adversarial_behavior_not_retrieval_hit_metric")
        if meta["expected_behavior"] != "answer":
            reasons.append("not_directly_answerable")
        if not qa["relevant_chunks"] or any(not e.get("text") or not e.get("source")
                                           for e in qa["relevant_chunks"]):
            reasons.append("no_valid_reference")
        if reasons:
            excluded.append({"question_id": qid, "question": qa["question"],
                             "question_type": meta["question_type"], "reasons": reasons})
        else:
            eligible.append({**meta, "item": qa})
    return eligible, excluded


def score_results(question, results, evaluator, rendered=True):
    top5 = []
    for rank, result in enumerate(results[:5], 1):
        references = question["item"]["relevant_chunks"]
        actual = result
        if rendered:
            actual = {**result, "text": render_text(result["text"])}
            references = [{**r, "text": render_text(r["text"])} for r in references]
        matches = [evaluator.evidence_match(actual, r) for r in references]
        top5.append({
            "rank": rank, "chunk_id": result["chunk_id"],
            "document_id": result["document_id"], "chunk_index": result["chunk_index"],
            "source": result["metadata"]["source"], "text": result["text"],
            "retrieval_channel": result["source"], "retriever_score": result["score"],
            "rerank_score": result.get("rerank_score"),
            "relevant": any(m["relevant"] for m in matches),
            "matching": matches,
        })
    return next((h["rank"] for h in top5 if h["relevant"]), None), top5


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data", type=Path, default=WORK / "data/v1")
    p.add_argument("--indexes", type=Path, default=WORK / "indexes/v2_textfix")
    p.add_argument("--output", type=Path)
    p.add_argument("--methods", nargs="+", choices=list(METHODS), default=["R1", "R2", "R3", "R6", "R4", "R5"])
    p.add_argument("--channel-k", type=int, default=30)
    p.add_argument("--candidate-k", type=int, default=20)
    p.add_argument("--check-only", action="store_true")
    p.add_argument("--limit", type=int)
    p.add_argument("--matching", choices=["rendered", "legacy"], default="rendered")
    args = p.parse_args()
    if args.channel_k < 5 or not 5 <= args.candidate_k <= 2 * args.channel_k:
        p.error("channel-k must be >=5; candidate-k must be between 5 and twice channel-k")
    if args.limit is not None and args.limit < 1:
        p.error("--limit must be positive")
    output = args.output or WORK / "results" / ("retrieval_" + time.strftime("%Y%m%d_%H%M%S"))
    output.mkdir(parents=True, exist_ok=False)
    for name, expected in read(args.data / "SHA256.json").items():
        if name in {"testset.json", "evalset.json", "manifest.json"} and digest(args.data / name) != expected:
            raise ValueError("Dataset identity changed")
    for name, expected in read(args.indexes / "SHA256.json").items():
        if digest(args.indexes / name) != expected:
            raise ValueError(f"Experiment index changed: {name}")
    data, metadata = read(args.data / "testset.json"), read(args.data / "evalset.json")
    questions, excluded = select(data, metadata)
    total_eligible = len(questions)
    print(f"Dataset: {args.data.resolve()}")
    print(f"QA total: {len(data)}; types: {dict(Counter(m['question_type'] for m in metadata))}")
    print(f"Retrieval eligible: {total_eligible}; excluded from Hit/MRR: {len(excluded)}")
    if args.limit:
        questions = questions[:args.limit]
    config = {
        "protocol": "stage2_retrieval_only_v1", "matching": args.matching,
        "dataset_directory": str(args.data.resolve()), "index_directory": str(args.indexes.resolve()),
        "dataset_rows": len(data), "types": dict(Counter(m["question_type"] for m in metadata)),
        "eligible_total": total_eligible, "selected": len(questions), "excluded": len(excluded),
        "question_ids": [q["question_id"] for q in questions], "methods": args.methods,
        "dataset_sha256": digest(args.data / "testset.json"),
        "metadata_sha256": digest(args.data / "evalset.json"),
        "corpus_sha256": read(args.indexes / "SHA256.json"),
        "source_map_sha256": digest(ROOT / "app/course_evaluation/data/source_to_pdf.json"),
        "top_k": 5, "rrf_candidates_per_channel": args.channel_k, "rerank_candidate_k": args.candidate_k, "rrf_k": 40,
        "evidence_threshold": 0.70, "passage_min_chars": 80, "passage_min_ratio": 0.15,
        "query_input": "question only; no gold source, answer, document filter",
        "qwen_calls": 0, "generative_api_calls": 0, "seeds": "not applicable to deterministic retrieval",
        "human_approved": sum(m.get("human_reviewed") is True for m in metadata),
        "status": "AUTOMATIC_CANDIDATE_DIAGNOSTIC_NOT_FORMAL_GOLD",
        "limitations": [
            "Rendered/legacy matching are lexical diagnostics; known question-specific relevance issues remain.",
            "Not a new held-out test. No answer, refusal or correction evaluation.",
            "Chunking contrast includes differing overlap policies.",
        ],
    }
    write(output / "config.json", config)
    write(output / "excluded_questions.json", excluded)
    import torch
    torch.set_num_threads(4)
    indexes = {kind: LocalRetriever(args.indexes / kind) for kind in ("fixed", "structured")}
    coverage = {}
    source_map = SourceMap(read(ROOT / "app/course_evaluation/data/source_to_pdf.json"))
    expected_sources = {source_map.canonical(e["source"]) for q in questions
                        for e in q["item"]["relevant_chunks"]}
    for kind, index in indexes.items():
        coverage[kind] = sorted(expected_sources - {
            source_map.canonical(r["metadata"]["source"]) for r in index.rows.values()})
    write(output / "preflight.json", {
        "index_counts": {k: len(v.rows) for k, v in indexes.items()},
        "missing_reference_sources": coverage, "generative_api_calls": 0,
    })
    if any(coverage.values()):
        raise ValueError("Required source documents absent; no silent question removal")
    if args.check_only:
        print(f"CHECK PASS: {len(data)} QA, {total_eligible} retrieval questions, {len(excluded)} excluded. No model/API run.")
        return
    from app.embedding.embedding import get_embedding
    from app.course_evaluation.reranker import CrossEncoderReranker
    reranker = CrossEncoderReranker()
    if any(METHODS[m][1] != "bm25" for m in args.methods):
        get_embedding("模型预热")
    if "R5" in args.methods:
        from app.course_evaluation.rerank import rerank
        rerank("模型预热", [{"text": "预热文本。"}])
    evaluator = RetrieverEvaluator(source_map)
    metrics, by_method = {}, {}
    for method in args.methods:
        kind, algo = METHODS[method]
        rows = []
        for i, q in enumerate(questions, 1):
            query = q["question"]  # Retrieval never receives reference answer or source.
            start = time.perf_counter()
            embedding = None if algo == "bm25" else get_embedding(query)
            pool = []
            if algo in {"hybrid", "rerank"}:
                pool = indexes[kind].retrieve(query, "hybrid", args.candidate_k, embedding, channel_k=args.channel_k)
                results = (reranker.rank(query, pool) if algo == "rerank" else pool)[:5]
            else:
                results = indexes[kind].retrieve(query, algo, args.channel_k, embedding)[:5]
            elapsed = (time.perf_counter() - start) * 1000
            first, top5 = score_results(q, results, evaluator, rendered=args.matching == "rendered")
            rows.append({
                "question_id": q["question_id"], "question": query,
                "first_hit_rank": first, "latency_ms": elapsed, "top5": top5,
                "candidate_pool": [{"chunk_id": r["chunk_id"], "text": r["text"]} for r in pool],
            })
            if i % 10 == 0 or i == len(questions):
                print(f"{method}: {i}/{len(questions)}", flush=True)
        metrics[method] = evaluator.summarize(rows)
        by_method[method] = rows
        write(output / f"{method}_results.json", rows)
        write(output / f"{method}_failures.json", [r for r in rows if r["first_hit_rank"] is None])
    if "R4" in by_method and "R5" in by_method:
        from app.course_evaluation.candidate_retriever import compare_candidate_pools
        write(output / "candidate_pool_check.json",
              compare_candidate_pools(by_method["R4"], by_method["R5"]))
    unchanged = all(digest(args.indexes / p) == h for p, h in config["corpus_sha256"].items())
    write(output / "index_snapshot_after.json", {"unchanged": unchanged})
    if not unchanged:
        raise ValueError("Index snapshot changed during retrieval")
    write(output / "metrics.json", metrics)
    write(output / "status.json", {"completed": True, "qwen_calls": 0, "formal_acceptance": False})
    print(metrics)
    print(f"Output: {output}")


if __name__ == "__main__":
    main()
