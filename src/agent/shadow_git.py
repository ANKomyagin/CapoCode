import os
import subprocess
from pathlib import Path


class ShadowGit:
    def __init__(self, work_dir: str = "."):
        self.work_dir = Path(work_dir).resolve()
        self.git_dir = self.work_dir / ".capocode_state"

        self.env = os.environ.copy()
        self.env["GIT_DIR"] = str(self.git_dir)
        self.env["GIT_WORK_TREE"] = str(self.work_dir)

        self.available = False
        try:
            subprocess.run(["git", "--version"], capture_output=True, check=True)
            self.available = True
            self._init_repo()
        except (FileNotFoundError, subprocess.CalledProcessError):
            pass

    def _init_repo(self):
        if not self.git_dir.exists():
            self.git_dir.mkdir(parents=True)
            subprocess.run(["git", "init"], env=self.env, cwd=self.work_dir)

            exclude_path = self.git_dir / "info" / "exclude"
            exclude_path.parent.mkdir(parents=True, exist_ok=True)
            with open(exclude_path, "w", encoding="utf-8") as f:
                f.write(
                    ".capocode_state/\n"
                    "capocode.db\n"
                    "capocode.db-journal\n"
                    "usage_state.json\n"
                    ".venv/\n"
                    "venv/\n"
                    "__pycache__/\n"
                    ".env\n"
                    ".idea/\n"
                    ".project_snapshots/\n"
                )

            self.commit_if_dirty("Initial commit")

    def commit_if_dirty(self, message: str) -> str | None:
        """Делает коммит только если есть реальные изменения в рабочей папке."""
        if not self.available:
            return None

        subprocess.run(["git", "add", "-A"], env=self.env, cwd=self.work_dir)

        res_status = subprocess.run(
            ["git", "status", "--porcelain"],
            env=self.env,
            cwd=self.work_dir,
            capture_output=True,
            text=True,
        )
        if not res_status.stdout.strip():
            return None

        subprocess.run(
            ["git", "commit", "-m", message],
            env=self.env,
            cwd=self.work_dir,
            capture_output=True,
            text=True,
        )

        res_hash = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            env=self.env,
            cwd=self.work_dir,
            capture_output=True,
            text=True,
        )
        return res_hash.stdout.strip() if res_hash.returncode == 0 else None

    def checkout(self, commit_hash: str) -> bool:
        if not self.available or not commit_hash:
            return False

        subprocess.run(["git", "clean", "-fd"], env=self.env, cwd=self.work_dir)
        subprocess.run(
            ["git", "reset", "--hard", commit_hash],
            env=self.env,
            cwd=self.work_dir,
        )
        return True

    def prune(self) -> None:
        """Очищает зависшие (orphan) коммиты и файлы из .capocode_state."""
        if not self.available:
            return
        subprocess.run(
            ["git", "gc", "--prune=now", "--quiet"],
            env=self.env,
            cwd=self.work_dir,
        )
