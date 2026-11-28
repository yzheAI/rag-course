"""FAISS Top-10 + BM25 Top-10, deduplicate, CrossEncoder Top-5. No RRF/LLM."""
import time
from .common import ROOT, WORK, read, write, digest
from .run_baseline import LocalRetriever
from .run_retrieval import select, score_results
from app.course_evaluation.evaluator import SourceMap, RetrieverEvaluator


def main():
    import torch
    torch.set_num_threads(4)
    data_dir = WORK / "data/v1"
    index_dir = WORK / "indexes/v2_textfix"
    output = WORK / "results" / ("union_rerank_" + time.strftime("%Y%m%d_%H%M%S"))
    output.mkdir(parents=True, exist_ok=False)
    hashes = read(index_dir / "SHA256.json")
    for name, value in hashes.items():
        if digest(index_dir / name) != value:
            raise ValueError("Index hash mismatch: " + name)
    for name, value in read(data_dir / "SHA256.json").items():
        if digest(data_dir / name) != value:
            raise ValueError("Data hash mismatch: " + name)
    questions, excluded = select(read(data_dir / "testset.json"), read(data_dir / "evalset.json"))
    if len(questions) != 48:
        raise ValueError("Expected original 48 eligible questions")
    index = LocalRetriever(index_dir / "structured")
    source_map = SourceMap(read(ROOT / "app/course_evaluation/data/source_to_pdf.json"))
    evaluator = RetrieverEvaluator(source_map)
    from app.embedding.embedding import get_embedding_model
    from app.course_evaluation.reranker import CrossEncoderReranker
    model = get_embedding_model()
    reranker = CrossEncoderReranker()
    model.encode("模型预热", normalize_embeddings=True)
    reranker.rank("模型预热", [{"text": "预热文本。"}])
    write(output / "config.json", {
        "method": "FAISS10_BM2510_union_CrossEncoder5", "rrf": False,
        "dataset_sha256": digest(data_dir / "testset.json"),
        "metadata_sha256": digest(data_dir / "evalset.json"),
        "index_sha256": hashes, "index_directory": str(index_dir),
        "question_ids": [q["question_id"] for q in questions],
        "faiss_k": 10, "bm25_k": 10, "top_k": 5,
        "deduplication": "chunk_id; shared chunks scored once; no refill",
        "matching": "rendered; unchanged existing evidence matcher",
        "evidence_threshold": 0.70, "passage_min_chars": 80, "passage_min_ratio": 0.15,
        "embedding": "existing model.encode(normalize_embeddings=True), Redis cache bypassed",
        "query_input": "question only; no gold source/answer/document filter",
        "qwen_calls": 0, "formal_gold": False, "human_review": "pending"
    })
    write(output / "excluded_questions.json", excluded)
    rows = []
    for i, q in enumerate(questions, 1):
        query = q["question"]
        start = time.perf_counter()
        embedding = model.encode(query, normalize_embeddings=True)
        faiss_docs = index.retrieve(query, "faiss", 10, embedding)
        bm25_docs = index.retrieve(query, "bm25", 10)
        pool = {}
        for doc in faiss_docs + bm25_docs:
            if doc["chunk_id"] not in pool:
                pool[doc["chunk_id"]] = {**doc, "channels": []}
            pool[doc["chunk_id"]]["channels"].append(doc["source"])
        ranked = reranker.rank(query, list(pool.values()))
        elapsed = (time.perf_counter() - start) * 1000
        first, top5 = score_results(q, ranked[:5], evaluator, rendered=True)
        rows.append({"question_id": q["question_id"], "question": query,
                     "first_hit_rank": first, "latency_ms": elapsed, "top5": top5,
                     "raw_candidates": len(faiss_docs) + len(bm25_docs),
                     "unique_candidates": len(pool),
                     "faiss_ids": [d["chunk_id"] for d in faiss_docs],
                     "bm25_ids": [d["chunk_id"] for d in bm25_docs],
                     "candidate_pool": ranked})
        write(output / "results.json", rows)
        print(f"Union+CE: {i}/{len(questions)}", flush=True)
    metrics = evaluator.summarize(rows)
    write(output / "metrics.json", metrics)
    write(output / "failures.json", [r for r in rows if r["first_hit_rank"] is None])
    unchanged = all(digest(index_dir / n) == h for n, h in hashes.items())
    write(output / "status.json", {"completed": True, "index_unchanged": unchanged,
                                   "qwen_calls": 0, "formal_gold": False})
    if not unchanged:
        raise ValueError("Index changed")
    print(metrics)
    print("Output:", output)


if __name__ == "__main__":
    main()
