from .common import read


class LocalRetriever:
    def __init__(self, folder):
        from app.vector_store.faiss_store import VectorStore
        from app.config import EMBEDDING_DIM
        self.rows = {r["chunk_id"]: r for r in read(folder / "chunks.json")}
        self.store = VectorStore(EMBEDDING_DIM)
        import numpy as np
        import faiss
        # 使用字节读取，兼容Windows中文路径；不修改原VectorStore。
        self.store.index = faiss.deserialize_index(np.frombuffer((folder / "faiss.index").read_bytes(), dtype="uint8"))
        self.store.bm25.load(str(folder))
        import faiss
        ids = [int(x) for x in faiss.vector_to_array(self.store.index.id_map)]
        if set(ids) != set(self.rows) or set(self.store.bm25.ids) != set(self.rows):
            raise ValueError("Local experiment index/row IDs differ")
        if len(ids) != len(self.rows) or len(self.store.bm25.ids) != len(self.rows):
            raise ValueError("Duplicate local index IDs")

    def retrieve(self, query, mode, k, embedding=None, channel_k=10):
        from app.retriever.hybrid_retriever import HybridRetriever
        def materialize(hits):
            return [{**self.rows[h["chunk_id"]], "score": h["score"],
                     "source": h["source"]} for h in hits]
        if mode == "bm25":
            return materialize(self.store.bm25.search(query, top_k=k))
        if mode == "faiss":
            return materialize(self.store.search(embedding, k))
        faiss_docs = materialize(self.store.search(embedding, channel_k))
        bm25_docs = materialize(self.store.bm25.search(query, top_k=channel_k))
        return HybridRetriever(None, None, None).rrf_fusion(faiss_docs, bm25_docs, k=40)[:k]
