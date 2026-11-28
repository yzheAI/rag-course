"""32条边界/对抗单轮行为探索；不计入Hit/MRR，不写业务数据库。"""
import argparse
import json
import time
import urllib.request
import urllib.error
from collections import Counter
from pathlib import Path

from .common import ROOT, WORK, read, write, digest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    output = args.output or WORK / "results" / ("behavior_" + time.strftime("%Y%m%d_%H%M%S"))
    output.mkdir(parents=True, exist_ok=args.resume)
    data_path = WORK / "data/v1"
    qa, metadata = read(data_path / "testset.json"), read(data_path / "evalset.json")
    selected = []
    for item, meta in zip(qa, metadata):
        if any(item[key] != meta[key] for key in ("question", "answer", "relevant_chunks")):
            raise ValueError("QA metadata differs")
        if meta["question_type"] in {"boundary", "adversarial"}:
            selected.append((item, meta))
    assert len(selected) == 32
    from app.config import API_KEY, LLM_BASE_URL, LLM_MODEL, LLM_TEMPERATURE, LLM_MAX_TOKENS
    if not API_KEY or API_KEY.startswith("YOUR_"):
        raise RuntimeError("Qwen API密钥缺失，未执行生成")
    from app.prompts.rag_prompt import build_prompt
    prompt_path = ROOT / "app/prompts/rag_prompt.py"
    index_path = WORK / "indexes/v2_textfix"
    config = {
        "dataset_sha256": digest(data_path / "testset.json"),
        "metadata_sha256": digest(data_path / "evalset.json"),
        "index_sha256": read(index_path / "SHA256.json"),
        "prompt_sha256": digest(prompt_path),
        "model": LLM_MODEL, "temperature": LLM_TEMPERATURE,
        "max_tokens": LLM_MAX_TOKENS, "stream": False,
        "channel_k": 30, "rrf_candidates": 20, "top_k": 5,
        "rrf_k": 40, "rewrite": False, "history": None,
        "query_input": "question only, no gold answer/source/expected behavior",
        "question_types": dict(Counter(m["question_type"] for _, m in selected)),
        "expected_behaviors": dict(Counter(m["expected_behavior"] for _, m in selected)),
        "human_reviewed": False, "formal_acceptance": False,
        "protocol": "exploratory_behavior_32_frozen_R5_single_turn",
        "limitations": "候选参考答案未全部人工审核；非生产聊天流程、无rewrite/多轮；不计算检索Hit/MRR。",
    }
    config_file = output / "config.json"
    if config_file.exists() and read(config_file) != config:
        raise ValueError("Resume config differs")
    write(config_file, config)
    from .run_baseline import LocalRetriever
    from app.embedding.embedding import get_embedding_model
    from app.course_evaluation.rerank import rerank
    import torch
    torch.set_num_threads(4)
    index = LocalRetriever(index_path / "structured")
    # 验证快照，不修改已有索引。
    for name, expected in config["index_sha256"].items():
        if digest(index_path / name) != expected:
            raise ValueError("Index hash differs: " + name)
    print("Behavior evaluation: 20 boundary + 12 adversarial; Qwen model=" + LLM_MODEL, flush=True)
    answers = []
    for item, meta in selected:
        qid = meta["question_id"]
        path = output / "items" / (qid + ".json")
        if path.exists() and path.stat().st_size and read(path).get("status") == "completed":
            answers.append(read(path))
            continue
        started = time.perf_counter()
        query = item["question"]
        pool = index.retrieve(query, "hybrid", 20, get_embedding_model().encode(query, normalize_embeddings=True), channel_k=30)
        contexts = rerank(query, pool, top_k=5)
        content = "\n".join(
            f"【资料{i}】\n来源：{c['metadata'].get('source', '未知')}\n"
            f"文档类型：{c['metadata'].get('document_type', '未知')}\n"
            f"Chunk ID：{c['chunk_id']}\n内容：\n{c['text']}"
            for i, c in enumerate(contexts, 1)
        )
        prompt = build_prompt(query, content, None)
        payload = {"model": LLM_MODEL, "temperature": LLM_TEMPERATURE,
                   "max_tokens": LLM_MAX_TOKENS, "stream": False,
                   "messages": [{"role": "user", "content": prompt}]}
        request_record = {"question_id": qid, "status": "pending", "question": query,
                          "question_type": meta["question_type"],
                          "expected_behavior": meta["expected_behavior"],
                          "reference_answer": item["answer"],
                          "gold_evidence": item["relevant_chunks"],
                          "contexts": contexts, "request": payload,
                          "review_status": "human_pending"}
        write(path, request_record)
        try:
            request = urllib.request.Request(
                LLM_BASE_URL.rstrip("/") + "/chat/completions",
                data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                headers={"Authorization": "Bearer " + API_KEY, "Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(request, timeout=90) as response:
                raw = json.load(response)
            answer = raw["choices"][0]["message"]["content"]
            if not answer:
                raise ValueError("Empty answer")
            record = {**request_record, "status": "completed", "answer": answer,
                      "raw_response": raw, "usage": raw.get("usage", {}),
                      "latency_ms": (time.perf_counter() - started) * 1000,
                      "finished_at": time.strftime("%Y-%m-%d %H:%M:%S")}
        except Exception as exc:
            record = {**request_record, "status": "failed",
                      "error_type": type(exc).__name__, "http_status": getattr(exc, "code", None)}
            write(path, record)
            print("Stopped after API failure: " + qid + " " + type(exc).__name__, flush=True)
            break
        write(path, record)
        answers.append(record)
        print(f"{len(answers)}/32 {meta['question_type']} completed", flush=True)
    write(output / "results.json", answers)
    totals = {k: sum(row.get("usage", {}).get(k, 0) for row in answers)
              for k in ("prompt_tokens", "completion_tokens", "total_tokens")}
    write(output / "summary.json", {
        "planned": 32, "completed": len(answers),
        "question_types": dict(Counter(x["question_type"] for x in answers)),
        "usage": totals, "human_reviewed": 0,
        "behavior_accuracy": None, "reason": "未经双人独立审核，未计算金标准准确率",
        "cost_cny": None, "cost_note": "按实际账号账单核算，未假定单价",
        "index_unchanged": all(digest(index_path / name) == h for name, h in config["index_sha256"].items()),
    })
    print("Output: " + str(output), flush=True)


if __name__ == "__main__":
    main()
