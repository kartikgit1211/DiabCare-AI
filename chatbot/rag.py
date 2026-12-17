"""Local knowledge-base chunker and vector store (FAISS + TF-IDF / sentence-transformers)."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer

from chatbot.safety import strip_prompt_injection_lines

faiss = None
if os.environ.get("USE_FAISS", "0" if sys.platform == "win32" else "1") == "1":
    try:
        import faiss  # type: ignore[no-redef]
    except (ImportError, OSError):
        faiss = None

KB_DIR = Path(__file__).resolve().parent / "knowledge_base"


@dataclass
class KBChunk:
    """Indexed knowledge-base section with citation metadata."""

    chunk_id: int
    source_name: str
    section: str
    text: str


class LocalVectorIndex:
    """FAISS vector store backed by sentence-transformers (if enabled/cached) or deterministic TF-IDF."""

    def __init__(self, kb_dir: Path | None = None, min_score: float = 0.12):
        self.kb_dir = kb_dir or KB_DIR
        self.min_score = min_score
        self.chunks: list[KBChunk] = []
        self._vectorizer: TfidfVectorizer | None = None
        self._st_model = None
        self._index = None
        self._matrix: np.ndarray | None = None
        self._build_index()

    def _load_chunks(self) -> list[KBChunk]:
        chunks: list[KBChunk] = []
        cid = 0
        for md_file in sorted(self.kb_dir.glob("*.md")):
            raw = md_file.read_text(encoding="utf-8")
            # Strip any injected directive text inside KB docs defensively
            safe_raw = strip_prompt_injection_lines(raw)
            source_name = md_file.stem
            for line in safe_raw.splitlines():
                if line.startswith("Source:"):
                    source_name = line.replace("Source:", "").strip()
                    break

            current_sec = "Overview"
            buf: list[str] = []
            for line in safe_raw.splitlines():
                if line.startswith("# "):
                    current_sec = line[2:].strip()
                elif line.startswith("## "):
                    if buf:
                        text = "\n".join(buf).strip()
                        if len(text) > 30:
                            chunks.append(KBChunk(cid, source_name, current_sec, text))
                            cid += 1
                        buf = []
                    current_sec = line[3:].strip()
                elif not line.startswith("Source:") and not line.startswith("Licence:"):
                    buf.append(line)

            if buf:
                text = "\n".join(buf).strip()
                if len(text) > 30:
                    chunks.append(KBChunk(cid, source_name, current_sec, text))
                    cid += 1
        return chunks

    def _embed_texts(self, texts: list[str], fit: bool = False) -> np.ndarray:
        use_st = os.environ.get("USE_SENTENCE_TRANSFORMERS", "0") == "1"
        if use_st:
            try:
                if self._st_model is None:
                    from sentence_transformers import SentenceTransformer

                    model_name = os.environ.get("EMBEDDING_MODEL", "all-MiniLM-L6-v2")
                    self._st_model = SentenceTransformer(model_name)
                vecs = self._st_model.encode(texts, normalize_embeddings=True)
                return np.asarray(vecs, dtype=np.float32)
            except Exception:
                self._st_model = None

        if fit or self._vectorizer is None:
            self._vectorizer = TfidfVectorizer(ngram_range=(1, 2), stop_words="english")
            mat = self._vectorizer.fit_transform(texts).toarray().astype(np.float32)
        else:
            mat = self._vectorizer.transform(texts).toarray().astype(np.float32)

        norms = np.linalg.norm(mat, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        return mat / norms

    def _build_index(self) -> None:
        self.chunks = self._load_chunks()
        if not self.chunks:
            return
        corpus = [f"{c.section}. {c.text}" for c in self.chunks]
        vecs = self._embed_texts(corpus, fit=True)
        self._matrix = vecs
        if faiss is not None:
            self._index = faiss.IndexFlatIP(vecs.shape[1])
            self._index.add(vecs)

    def retrieve(self, query: str, top_k: int = 3) -> list[tuple[KBChunk, float]]:
        """Retrieve top_k relevant chunks above min_score."""
        if not self.chunks or self._matrix is None:
            return []
        q_vec = self._embed_texts([query], fit=False)
        k = min(top_k, len(self.chunks))
        if self._index is not None:
            scores, idxs = self._index.search(q_vec, k)
            score_row, idx_row = scores[0], idxs[0]
        else:
            sims = np.dot(self._matrix, q_vec[0])
            idx_row = np.argsort(-sims)[:k]
            score_row = sims[idx_row]

        results: list[tuple[KBChunk, float]] = []
        for idx, score in zip(idx_row, score_row, strict=True):
            if int(idx) >= 0 and float(score) >= self.min_score:
                results.append((self.chunks[int(idx)], round(float(score), 4)))
        return results
