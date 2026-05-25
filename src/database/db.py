import sqlite3
import time
from datetime import datetime
from pathlib import Path


class DatabaseManager:
    def __init__(self, db_path: str = "capocode.db"):
        self.db_path = Path(db_path)
        self._init_db()

    def _get_connection(self):
        return sqlite3.connect(self.db_path)

    def _init_db(self):
        with self._get_connection() as conn:
            cursor = conn.cursor()

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS requests_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    key_id TEXT NOT NULL,
                    model_name TEXT NOT NULL,
                    timestamp INTEGER NOT NULL,
                    tokens INTEGER DEFAULT 0
                )
            """)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS chats (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    chat_id INTEGER,
                    role TEXT,
                    content TEXT,
                    ignored BOOLEAN DEFAULT 0,
                    FOREIGN KEY (chat_id) REFERENCES chats (id)
                )
            """)

            for col in [
                "tool_calls TEXT",
                "tool_call_id TEXT",
                "parent_id INTEGER",
                "commit_hash TEXT",
            ]:
                try:
                    cursor.execute(f"ALTER TABLE messages ADD COLUMN {col}")
                except sqlite3.OperationalError:
                    pass

            try:
                cursor.execute("ALTER TABLE chats ADD COLUMN current_leaf_id INTEGER")
            except sqlite3.OperationalError:
                pass

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS file_embeddings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    file_path TEXT NOT NULL,
                    file_hash TEXT NOT NULL,
                    chunk_index INTEGER NOT NULL,
                    chunk_text TEXT NOT NULL,
                    embedding_vector TEXT NOT NULL
                )
            """)

            conn.commit()

    def check_limits(
        self, key_id: str, model_name: str, limits: dict, estimated_tokens: int = 1000
    ) -> bool:
        """Проверяет, не превысил ли ключ лимиты RPM, TPM, RPD."""
        now = int(time.time())
        minute_ago = now - 60
        today_start = int(
            datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        )

        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT COUNT(*), SUM(tokens) FROM requests_log
                WHERE key_id = ? AND model_name = ? AND timestamp >= ?
                """,
                (key_id, model_name, minute_ago),
            )
            rpm_used, tpm_used = cursor.fetchone()
            tpm_used = tpm_used or 0

            cursor.execute(
                """
                SELECT COUNT(*) FROM requests_log
                WHERE key_id = ? AND model_name = ? AND timestamp >= ?
                """,
                (key_id, model_name, today_start),
            )
            rpd_used = cursor.fetchone()[0]

        if limits.get("RPM") and rpm_used >= limits["RPM"]:
            return False
        if limits.get("TPM") and (tpm_used + estimated_tokens) >= limits["TPM"]:
            return False
        if limits.get("RPD") and rpd_used >= limits["RPD"]:
            return False

        return True

    def log_request(self, key_id: str, model_name: str, tokens: int) -> None:
        """Записывает успешный запрос в лог."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO requests_log (key_id, model_name, timestamp, tokens)
                VALUES (?, ?, ?, ?)
                """,
                (key_id, model_name, int(time.time()), tokens),
            )
            conn.commit()

    def create_chat(self, title: str) -> int:
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("INSERT INTO chats (title) VALUES (?)", (title,))
            conn.commit()
            return cursor.lastrowid

    def get_all_chats(self) -> list:
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT id, title, created_at FROM chats ORDER BY id DESC")
            return cursor.fetchall()

    def get_chat_title(self, chat_id: int) -> str:
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT title FROM chats WHERE id = ?", (chat_id,))
            row = cursor.fetchone()
            return row[0] if row else ""

    def update_chat_title(self, chat_id: int, new_title: str) -> None:
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("UPDATE chats SET title = ? WHERE id = ?", (new_title, chat_id))
            conn.commit()

    def delete_chat(self, chat_id: int) -> None:
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM messages WHERE chat_id = ?", (chat_id,))
            cursor.execute("DELETE FROM chats WHERE id = ?", (chat_id,))
            conn.commit()

    def get_chat_leaf_id(self, chat_id: int) -> int | None:
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT current_leaf_id FROM chats WHERE id = ?", (chat_id,))
            row = cursor.fetchone()
            if row and row[0]:
                return row[0]
            cursor.execute(
                "SELECT id FROM messages WHERE chat_id = ? ORDER BY id DESC LIMIT 1",
                (chat_id,),
            )
            row = cursor.fetchone()
            return row[0] if row else None

    def update_chat_leaf_id(self, chat_id: int, leaf_id: int) -> None:
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "UPDATE chats SET current_leaf_id = ? WHERE id = ?",
                (leaf_id, chat_id),
            )
            conn.commit()

    def add_message(
        self,
        chat_id: int,
        role: str,
        content: str,
        ignored: bool = False,
        tool_calls: str | None = None,
        tool_call_id: str | None = None,
        parent_id: int | None = None,
        commit_hash: str | None = None,
    ) -> int:
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO messages (chat_id, role, content, ignored, tool_calls, tool_call_id, parent_id, commit_hash)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (chat_id, role, content, ignored, tool_calls, tool_call_id, parent_id, commit_hash))
            new_id = cursor.lastrowid
            cursor.execute(
                "UPDATE chats SET current_leaf_id = ? WHERE id = ?",
                (new_id, chat_id),
            )
            conn.commit()
            return new_id

    def update_message_content(self, msg_id: int, content: str, tool_calls: str | None = None):
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "UPDATE messages SET content = ?, tool_calls = ? WHERE id = ?",
                (content, tool_calls, msg_id),
            )
            conn.commit()

    def update_message_ignored(self, msg_id: int, ignored: bool):
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("UPDATE messages SET ignored = ? WHERE id = ?", (ignored, msg_id))
            conn.commit()

    def update_message_commit(self, msg_id: int, commit_hash: str):
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "UPDATE messages SET commit_hash = ? WHERE id = ?",
                (commit_hash, msg_id),
            )
            conn.commit()

    def get_message_path(self, leaf_id: int) -> list:
        path = []
        current_id = leaf_id
        with self._get_connection() as conn:
            cursor = conn.cursor()
            while current_id is not None:
                cursor.execute("""
                    SELECT id, role, content, ignored, tool_calls, tool_call_id, parent_id, commit_hash
                    FROM messages WHERE id = ?
                """, (current_id,))
                row = cursor.fetchone()
                if not row:
                    break
                path.insert(0, row)
                current_id = row[6]
        return path

    def fork_chat(self, source_chat_id: int, up_to_message_id: int, new_title: str) -> int:
        path_messages = self.get_message_path(up_to_message_id)
        if not path_messages:
            raise ValueError("Сообщение не найдено")

        new_chat_id = self.create_chat(new_title)
        old_to_new: dict[int, int] = {}

        for (
            old_id,
            role,
            content,
            ignored,
            tool_calls,
            tool_call_id,
            parent_id,
            commit_hash,
        ) in path_messages:
            new_parent_id = old_to_new.get(parent_id) if parent_id else None
            new_msg_id = self.add_message(
                chat_id=new_chat_id,
                role=role,
                content=content,
                ignored=bool(ignored),
                tool_calls=tool_calls,
                tool_call_id=tool_call_id,
                parent_id=new_parent_id,
                commit_hash=commit_hash,
            )
            old_to_new[old_id] = new_msg_id

        self.update_chat_leaf_id(new_chat_id, old_to_new[up_to_message_id])
        return new_chat_id

    def get_stored_file_hash(self, file_path: str) -> str | None:
        """Возвращает хэш файла, если он уже проиндексирован."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT file_hash FROM file_embeddings WHERE file_path = ? LIMIT 1",
                (file_path,),
            )
            row = cursor.fetchone()
            return row[0] if row else None

    def delete_file_embeddings(self, file_path: str) -> None:
        """Удаляет старые эмбеддинги файла при его изменении."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM file_embeddings WHERE file_path = ?", (file_path,))
            conn.commit()

    def save_chunk_embedding(
        self,
        file_path: str,
        file_hash: str,
        chunk_index: int,
        chunk_text: str,
        vector_json: str,
    ) -> None:
        """Сохраняет вектор и текст кусочка кода."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO file_embeddings (file_path, file_hash, chunk_index, chunk_text, embedding_vector)
                VALUES (?, ?, ?, ?, ?)
                """,
                (file_path, file_hash, chunk_index, chunk_text, vector_json),
            )
            conn.commit()

    def get_all_embeddings(self) -> list:
        """Достает все эмбеддинги для поиска."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT file_path, chunk_text, embedding_vector FROM file_embeddings"
            )
            return cursor.fetchall()
