import hashlib
import json
import math
import os
from pathlib import Path

from litellm import aembedding

from src.config.models import TaskCategory


class RagEngine:
    def __init__(self, db, router):
        self.db = db
        self.router = router

        self.ignored_dirs = {
            ".capocode_state",
            "capocode.db",
            "capocode.db-journal",
            "usage_state.json",
            ".venv",
            "venv",
            "__pycache__",
            ".git",
            ".idea",
            ".project_snapshots",
        }

        self.supported_extensions = {
            ".py",
            ".json",
            ".md",
            ".txt",
            ".tcss",
            ".css",
            ".html",
            ".sh",
            ".bat",
        }

    def _get_file_hash(self, path: Path) -> str:
        hasher = hashlib.sha256()
        with open(path, "rb") as f:
            while chunk := f.read(8192):
                hasher.update(chunk)
        return hasher.hexdigest()

    def _chunk_text(self, text: str, chunk_size: int = 50, overlap: int = 10) -> list[str]:
        lines = text.splitlines()
        if len(lines) <= chunk_size:
            return [text] if text.strip() else []
        chunks = []
        i = 0
        while i < len(lines):
            chunk_lines = lines[i : i + chunk_size]
            chunks.append("\n".join(chunk_lines))
            i += chunk_size - overlap
        return chunks

    async def index_project(self, work_dir: str = ".") -> None:
        """Фоновый индексатор проекта."""
        work_path = Path(work_dir).resolve()
        files_to_index = []

        for root, dirs, files in os.walk(work_path):
            dirs[:] = [d for d in dirs if d not in self.ignored_dirs]
            for file in files:
                file_path = Path(root) / file
                if file_path.suffix.lower() in self.supported_extensions:
                    files_to_index.append(file_path)

        for path in files_to_index:
            rel_path = str(path.relative_to(work_path))
            current_hash = self._get_file_hash(path)
            stored_hash = self.db.get_stored_file_hash(rel_path)

            if current_hash == stored_hash:
                continue

            self.db.delete_file_embeddings(rel_path)

            try:
                content = path.read_text(encoding="utf-8")
            except Exception:
                continue

            chunks = self._chunk_text(content)
            if not chunks:
                continue

            try:
                key, model_name = self.router.get_best_key_and_model(
                    TaskCategory.EMBEDDINGS,
                    estimated_tokens=max(len(content) // 4, 100),
                )
            except Exception:
                continue

            try:
                response = await aembedding(
                    model=model_name,
                    input=chunks,
                    api_key=key.actual_key,
                )

                for idx, (chunk_text, data) in enumerate(zip(chunks, response["data"])):
                    vector_json = json.dumps(data["embedding"])
                    self.db.save_chunk_embedding(
                        rel_path, current_hash, idx, chunk_text, vector_json
                    )

                self.router.track_usage(key.id, model_name, tokens=len(content) // 4)
            except Exception:
                pass

    async def search(self, query: str, top_k: int = 3) -> str:
        if not query.strip():
            return "Запрос пуст."

        try:
            key, model_name = self.router.get_best_key_and_model(
                TaskCategory.EMBEDDINGS, estimated_tokens=100
            )
            response = await aembedding(
                model=model_name,
                input=[query],
                api_key=key.actual_key,
            )
            query_vector = response["data"][0]["embedding"]
            self.router.track_usage(key.id, model_name, tokens=100)
        except Exception as e:
            return f"Ошибка эмбеддинга запроса: {e}"

        all_chunks = self.db.get_all_embeddings()
        if not all_chunks:
            return "Проект еще не проиндексирован. Попробуйте через секунду."

        results = []
        for file_path, chunk_text, vector_json in all_chunks:
            vector = json.loads(vector_json)
            sim = self._cosine_similarity(query_vector, vector)
            results.append((sim, file_path, chunk_text))

        results.sort(key=lambda x: x[0], reverse=True)
        top_results = results[:top_k]

        formatted = ["**Результаты семантического поиска по проекту:**\n"]
        for sim, file_path, text in top_results:
            if sim < 0.35:
                continue
            formatted.append(
                f"### Файл: `{file_path}` (Релевантность: {sim:.2f})\n```python\n{text}\n```\n"
            )

        if len(formatted) == 1:
            return "Ничего релевантного по вашему запросу не найдено."

        return "\n".join(formatted)

    def _cosine_similarity(self, v1: list[float], v2: list[float]) -> float:
        dot_product = sum(x * y for x, y in zip(v1, v2))
        norm_a = math.sqrt(sum(x * x for x in v1))
        norm_b = math.sqrt(sum(x * x for x in v2))
        if not norm_a or not norm_b:
            return 0.0
        return dot_product / (norm_a * norm_b)
