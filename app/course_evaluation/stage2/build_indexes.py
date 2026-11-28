"""Build isolated, local experiment indexes from the same uploaded PDFs."""
import argparse
import json
from collections import defaultdict
from pathlib import Path
from .common import WORK, write, digest, checksums


def fixed_chunks(text, size=200, overlap=40):
    if size <= 0 or not 0 <= overlap < size:
        raise ValueError("Invalid fixed chunk size/overlap")
    return [text[i:i + size] for i in range(0, len(text), size - overlap)
            if text[i:i + size].strip()]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--kb-id", type=int, default=85)
    p.add_argument("--output", type=Path, default=WORK / "indexes/v1")
    args = p.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    import torch
    torch.set_num_threads(4)
    from app.database.session import SessionLocal
    from app.models import KnowledgeBase, Document
    from app.document.loaders.pdf_structured_loader import load_pdf_structured
    from app.document.chunking.chunking import chunk_document, get_block_text, is_toc_page, is_page_number
    from app.embedding.embedding import get_embeddings
    from app.vector_store.faiss_store import VectorStore
    from app.config import EMBEDDING_DIM, EMBEDDING_MODEL
    EMBEDDING_REVISION = "not_pinned_in_original_config"
    source_docs = []
    corpora = defaultdict(list)
    with SessionLocal() as db:
        kb = db.query(KnowledgeBase).filter_by(id=args.kb_id).one()
        docs = db.query(Document).filter_by(kb_id=kb.id).order_by(Document.id).all()
        names = [d.filename for d in docs]
        if len(set(names)) != len(names):
            raise ValueError("Duplicate filenames: resolve protocol before corpus selection")
        identity = {"kb_id": kb.id, "kb_name": kb.name, "owner_id": kb.owner_id}
        for doc in docs:
            path = Path(doc.file_path)
            if path.suffix.lower() != ".pdf":
                raise ValueError("This corpus protocol expects the uploaded PDFs")
            pages = load_pdf_structured(str(path))
            # Same retained pages and blocks for both strategies.
            retained = []
            for page in pages:
                if is_toc_page(page):
                    continue
                blocks = [b for b in page["blocks"]
                          if get_block_text(b) and not is_page_number(get_block_text(b))]
                retained.append({**page, "blocks": blocks})
            flat = "".join(get_block_text(b) for page in retained for b in page["blocks"])
            structured = [c["text"] for c in chunk_document(retained, chunk_size=200) if c["text"].strip()]
            for mode, texts in (("fixed", fixed_chunks(flat)), ("structured", structured)):
                if not texts:
                    raise ValueError(f"Empty document under {mode}: {doc.filename}")
                for i, text in enumerate(texts):
                    corpora[mode].append({
                        "chunk_id": len(corpora[mode]) + 1, "text": text,
                        "document_id": doc.id, "chunk_index": i,
                        "metadata": {"source": doc.filename, "document_type": doc.document_type},
                    })
            source_docs.append({"document_id": doc.id, "source": doc.filename,
                                "pdf_sha256": digest(path), "extracted_chars": len(flat)})
    write(args.output / "sources.json", source_docs)
    for mode, rows in corpora.items():
        folder = args.output / mode
        folder.mkdir()
        write(folder / "chunks.json", rows)
        store = VectorStore(EMBEDDING_DIM)
        for start in range(0, len(rows), 64):
            batch = rows[start:start+64]
            store.add(get_embeddings([r["text"] for r in batch]),
                      [r["text"] for r in batch], [r["chunk_id"] for r in batch])
        store.save(str(folder))
        print(f"{mode}: {len(rows)} chunks", flush=True)
    write(args.output / "manifest.json", {
        **identity, "documents": len(source_docs),
        "embedding_model": EMBEDDING_MODEL, "embedding_revision": EMBEDDING_REVISION,
        "embedding_dim": EMBEDDING_DIM, "vector_normalized": True,
        "fixed": {"size_chars": 200, "overlap_chars": 40},
        "structured": {"size_chars_soft": 200, "overlap_sentences": 1},
        "counts": {k: len(v) for k, v in corpora.items()},
        "limitations": [
            "Chunking contrast includes boundary and overlap policy; not an isolated font-size ablation.",
            "Same PDF extraction/pre-filtering used; inherited parser/chunker limitations remain.",
            "IDs are local experiment IDs, not MySQL chunk IDs.",
        ],
        "chunking_implementation_sha256": digest(Path(__file__).resolve().parents[2] / "document/chunking/chunking.py"),
    })
    write(args.output / "SHA256.json", checksums(args.output))


if __name__ == "__main__":
    main()
