"""Full-KB retrieval metrics; no Oracle document filtering or answer generation."""
import hashlib
import json
import re
import time
import unicodedata
from collections import Counter
from pathlib import Path


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def text_hash(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def normalize_text(text):
    # Remove only layout/AsciiDoc line syntax. Preserve technical punctuation.
    text = unicodedata.normalize("NFC", text)
    lines = []
    for line in text.splitlines():
        if re.fullmatch(r"\s*(----+|====+|\[source[^\]]*\]|\[cols[^\]]*\])\s*", line):
            continue
        lines.append(line)
    return re.sub(r"\s+", "", "\n".join(lines))


def ngrams(text):
    return {text[i:i + 3] for i in range(max(0, len(text) - 2))}


class SourceMap:
    def __init__(self, mapping):
        self.mapping = dict(mapping)
        # Explicit aliases for the PDF names in the current QA export.
        for source, pdf in list(mapping.items()):
            self.mapping[pdf] = pdf
            if source.endswith(".zh-CN.md"):
                self.mapping[source.removesuffix(".zh-CN.md") + ".zh.pdf"] = pdf

    def canonical(self, source):
        name = str(source or "").replace("\\", "/").rsplit("/", 1)[-1]
        return self.mapping.get(name, name)


def select_questions(dataset, metadata, diagnostic=False):
    if len(metadata) != len(dataset):
        raise ValueError("QA and metadata row counts differ")
    selected, excluded = [], []
    seen_ids = set()
    seen_questions = set()
    for row, (item, meta) in enumerate(zip(dataset, metadata), 1):
        required = {"question", "answer", "kb_name", "category", "relevant_chunks"}
        if not required.issubset(item):
            raise ValueError(f"QA row {row}: missing fields")
        if (meta["question_sha256"] != text_hash(item["question"])
                or meta["answer_sha256"] != text_hash(item["answer"])
                or meta["row_1based"] != row):
            raise ValueError(f"QA row {row}: metadata binding mismatch")
        qid = meta["question_id"]
        if qid in seen_ids or item["question"] in seen_questions:
            raise ValueError(f"QA row {row}: duplicate question or ID")
        seen_ids.add(qid)
        seen_questions.add(item["question"])
        reasons = []
        evidence = item["relevant_chunks"]
        if not isinstance(evidence, list):
            raise ValueError(f"QA row {row}: relevant_chunks must be a list")
        if not evidence or any(not e.get("source") or not e.get("text", "").strip() for e in evidence):
            reasons.append("no_valid_evidence")
        if meta.get("question_type") != "normal":
            reasons.append("not_normal")
        if meta.get("expected_behavior") != "answer":
            reasons.append("not_direct_answer")
        if meta.get("classification_disputed"):
            reasons.append("classification_disputed")
        if diagnostic:
            if not meta.get("retrieval_eligible"):
                reasons.append("not_automatic_retrieval_candidate")
        elif not (meta.get("human_reviewed") is True
                  and meta.get("review_status") in {"human_approved", "human_reviewed", "approved"}):
            reasons.append("human_review_pending")
        record = {"question_id": qid, "row_1based": row,
                  "question": item["question"], "question_type": meta.get("question_type"),
                  "expected_behavior": meta.get("expected_behavior"),
                  "review_status": meta.get("review_status")}
        if reasons:
            excluded.append({**record, "reasons": reasons})
        else:
            selected.append({**record, "item": item})
    return selected, excluded


class RetrieverEvaluator:
    def __init__(self, source_map, evidence_threshold=0.70,
                 passage_min_chars=80, passage_min_coverage=0.15):
        self.source_map = source_map
        self.evidence_threshold = evidence_threshold
        self.passage_min_chars = passage_min_chars
        self.passage_min_coverage = passage_min_coverage

    def evidence_match(self, result, expected):
        metadata = result.get("metadata") or {}
        if isinstance(metadata, str):
            metadata = json.loads(metadata)
        actual_source = metadata.get("source", "")
        source_match = bool(actual_source) and (
            self.source_map.canonical(actual_source) == self.source_map.canonical(expected["source"])
        )
        actual = normalize_text(result.get("text", ""))
        gold = normalize_text(expected["text"])
        a, g = ngrams(actual), ngrams(gold)
        shared = len(a & g)
        coverage = shared / len(g) if g else 0.0
        precision = shared / len(a) if a else 0.0
        reason = "below_threshold"
        relevant = False
        if source_match and actual and gold:
            if gold in actual:
                relevant, reason = True, "complete_evidence_substring"
            elif actual in gold and len(actual) >= self.passage_min_chars and len(actual) / len(gold) >= self.passage_min_coverage:
                relevant, reason = True, "substantial_passage_substring"
            elif coverage >= self.evidence_threshold and shared >= 32:
                relevant, reason = True, "evidence_trigram_coverage"
        if not source_match:
            reason = "source_mismatch"
            relevant = False
        return {
            "relevant": relevant, "source_match": source_match,
            "expected_source": expected["source"], "actual_source": actual_source,
            "evidence_coverage": coverage, "passage_coverage": precision,
            "shared_trigrams": shared, "reason": reason,
        }

    def evaluate(self, db, retriever, questions, kb_name, owner_id, progress=None):
        rows = []
        for index, question in enumerate(questions, 1):
            start = time.perf_counter()
            # Gold source, evidence and answer NEVER enter the retriever.
            results = retriever.search(
                db=db, query=question["question"], kb_name=kb_name,
                owner_id=owner_id, top_k=5, filters=None, document_id=None,
            )
            elapsed = (time.perf_counter() - start) * 1000
            top5 = []
            for rank, result in enumerate(results[:5], 1):
                matches = [
                    self.evidence_match(result, expected)
                    for expected in question["item"]["relevant_chunks"]
                ]
                top5.append({
                    "rank": rank, "chunk_id": result.get("chunk_id"),
                    "text": result.get("text", ""), "retriever_score": result.get("score"),
                    "retrieval_channel": result.get("source"),
                    "rerank_score": result.get("rerank_score"),
                    "relevant": any(m["relevant"] for m in matches),
                    "match_score": max((m["evidence_coverage"] for m in matches), default=0),
                    "evidence_matches": matches,
                })
            first_hit = next((r["rank"] for r in top5 if r["relevant"]), None)
            row = {
                "question_id": question["question_id"], "question": question["question"],
                "first_hit_rank": first_hit, "latency_ms": elapsed, "top5": top5,
            }
            implementation = getattr(retriever, "retriever", retriever)
            candidates = getattr(implementation, "last_candidates", None)
            if candidates is not None:
                # Score only AFTER retrieval; candidate selection never sees gold evidence.
                row["candidate_pool"] = [{
                    "chunk_id": doc["chunk_id"], "text": doc["text"],
                    "source": (doc.get("metadata") or {}).get("source"),
                    "relevant": any(self.evidence_match(doc, e)["relevant"]
                                    for e in question["item"]["relevant_chunks"]),
                } for doc in candidates]
            rows.append(row)
            if progress and (index % 10 == 0 or index == len(questions)):
                progress(index, len(questions))
        return self.summarize(rows), rows

    @staticmethod
    def summarize(rows):
        total = len(rows)
        if not total:
            return {"evaluated": 0, "Hit@1": None, "Hit@3": None,
                    "Hit@5": None, "MRR@5": None, "mean_latency_ms": None}
        return {
            "evaluated": total,
            **{f"Hit@{k}": sum(r["first_hit_rank"] is not None and r["first_hit_rank"] <= k for r in rows) / total
               for k in (1, 3, 5)},
            "MRR@5": sum(1 / r["first_hit_rank"] if r["first_hit_rank"] else 0 for r in rows) / total,
            "mean_latency_ms": sum(r["latency_ms"] for r in rows) / total,
        }
