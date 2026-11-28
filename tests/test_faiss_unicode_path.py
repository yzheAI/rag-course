import tempfile
import unittest
from pathlib import Path

import faiss
import numpy as np

from app.vector_store.faiss_store import VectorStore


class VectorStorePathTest(unittest.TestCase):
    def test_unicode_path_round_trip(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as temp:
            path = Path(temp) / "中文知识库" / "索引"
            store = VectorStore(3)
            store.add(
                np.eye(3, dtype="float32"),
                ["回零配置", "G代码说明", "HAL参数"],
                [101, 102, 103],
            )
            store.save(str(path))
            restored = VectorStore(3)
            restored.load(str(path / "faiss.index"), str(path))
            self.assertEqual(restored.index.ntotal, 3)
            self.assertEqual(faiss.vector_to_array(restored.index.id_map).tolist(), [101, 102, 103])
            self.assertEqual(restored.bm25.ids, [101, 102, 103])
            self.assertEqual(restored.search([1, 0, 0], 1)[0]["chunk_id"], 101)
            restored.delete([102], str(path))
            again = VectorStore(3)
            again.load(str(path / "faiss.index"), str(path))
            self.assertEqual(set(faiss.vector_to_array(again.index.id_map).tolist()), {101, 103})
            self.assertEqual(set(again.bm25.ids), {101, 103})


if __name__ == "__main__":
    unittest.main()
