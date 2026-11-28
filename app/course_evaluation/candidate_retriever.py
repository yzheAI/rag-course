"""Record the baseline RRF Top-10 without changing its ranking."""
from app.retriever.base import BaseRetriever


class CandidateRecordingRetriever(BaseRetriever):
    def __init__(self, hybrid_retriever):
        self.hybrid_retriever = hybrid_retriever
        self.last_candidates = []

    def retrieve(self, db, query, kb_name, owner_id, top_k=5,
                 filters=None, document_id=None):
        docs = self.hybrid_retriever.retrieve(
            db=db, query=query, kb_name=kb_name, owner_id=owner_id,
            top_k=10, filters=filters, document_id=document_id,
        )
        self.last_candidates = docs
        return docs[:top_k]


def compare_candidate_pools(baseline, reranked):
    if len(baseline) != len(reranked):
        raise ValueError("C/D question counts differ")
    for c, d in zip(baseline, reranked):
        if c["question_id"] != d["question_id"]:
            raise ValueError("C/D question order differs")
        c_pool = [(r["chunk_id"], r["text"]) for r in c["candidate_pool"]]
        d_pool = [(r["chunk_id"], r["text"]) for r in d["candidate_pool"]]
        if c_pool != d_pool:
            raise ValueError(f"C/D candidate pools differ: {c['question_id']}")
    return {"questions": len(baseline), "identical_ordered_candidate_pools": True}
