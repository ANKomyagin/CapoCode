import json
import os
import random
from pathlib import Path
from dotenv import load_dotenv

from src.config.models import ApiKey, AppConfig, TaskCategory
from src.database.db import DatabaseManager


class KeyRouter:
    def __init__(self, config_path: str = "config.json"):
        self.config_path = Path(config_path)
        self.config: AppConfig = None
        self.keys_db: dict[str, ApiKey] = {}

        self.db = DatabaseManager()  # Подключаем нашу базу SQLite

        load_dotenv()
        self._load_config()

    def _load_config(self):
        if not self.config_path.exists():
            raise FileNotFoundError(f"Не найден {self.config_path}")

        with open(self.config_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        keys_list = []
        for k_data in data.get("keys", []):
            api_key = ApiKey(
                id=k_data["id"],
                provider=k_data["provider"],
                env_var=k_data["env_var"],
                type=k_data["type"],
                priority=k_data["priority"],
                model_limits=k_data.get("model_limits", {})
            )
            # Достаем токен из .env
            api_key.actual_key = os.getenv(api_key.env_var, "")
            keys_list.append(api_key)
            self.keys_db[api_key.id] = api_key

        default_perms = {
            "run_terminal_command": "ask",
            "read_file": "allow",
            "patch_file": "ask",
            "semantic_code_search": "allow",
        }

        tool_permissions = data.get("tool_permissions", default_perms)
        if "write_file" in tool_permissions and "patch_file" not in tool_permissions:
            tool_permissions = {**tool_permissions, "patch_file": tool_permissions["write_file"]}
            tool_permissions.pop("write_file", None)

        self.config = AppConfig(
            routing_strategy=data.get("routing_strategy", "balanced"),
            strategies_config=data.get("strategies_config", {}),
            keys=keys_list,
            tool_permissions=tool_permissions,
            custom_system_prompt=data.get("custom_system_prompt", ""),
        )

        self.config.keys.sort(key=lambda x: (x.type == "paid", x.priority))

    def save_app_settings(self, permissions: dict, prompt: str) -> None:
        """Сохраняет настройки инструментов и промпта в config.json."""
        self.config.tool_permissions = permissions
        self.config.custom_system_prompt = prompt

        with open(self.config_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        data["tool_permissions"] = permissions
        data["custom_system_prompt"] = prompt

        with open(self.config_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4)

    def _get_target_model(self, task_category: TaskCategory) -> str:
        """Определяет, какую модель мы хотим использовать, исходя из стратегии."""
        strategy = self.config.routing_strategy
        st_config = self.config.strategies_config

        if strategy == "single_model":
            return st_config.get("single_model")

        elif strategy == "balanced":
            # Если для категории не указана модель, фолбэчимся на planning
            return st_config["balanced"].get(task_category.value, st_config["balanced"].get("planning"))

        elif strategy == "task_specific":
            return st_config["task_specific"].get(task_category.value)

        raise ValueError(f"Неизвестная стратегия: {strategy}")

    def get_current_strategy_info(self) -> str:
        """Возвращает строку для статус-бара: Стратегия и Главная модель."""
        strategy = self.config.routing_strategy
        model = self._get_target_model(TaskCategory.PLANNING)
        return f"{strategy} ({model})"

    def set_strategy(self, new_strategy: str):
        """Меняет стратегию."""
        if new_strategy in self.config.strategies_config or new_strategy == "single_model":
            self.config.routing_strategy = new_strategy

            # Сохраняем обратно в JSON
            with open(self.config_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            data["routing_strategy"] = new_strategy
            with open(self.config_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=4)

    def get_best_key_and_model(
        self,
        task_category: TaskCategory,
        force_paid: bool = False,
        estimated_tokens: int = 1000,
    ) -> tuple[ApiKey, str]:
        target_model = self._get_target_model(task_category)
        if not target_model:
            raise ValueError(
                f"Не настроена модель для задачи {task_category.value} "
                f"в стратегии {self.config.routing_strategy}"
            )

        available_keys = []
        for key in self.config.keys:
            if not key.actual_key:
                continue
            if force_paid and key.type == "free":
                continue

            if target_model in key.model_limits:
                limits = key.model_limits[target_model]
                if isinstance(limits, int):
                    limits = {"RPD": limits}
                if self.db.check_limits(key.id, target_model, limits, estimated_tokens):
                    available_keys.append(key)

        if not available_keys:
            raise RuntimeError(
                f"Все ключи исчерпали минутные/дневные лимиты для {target_model}!"
            )

        free_available = [k for k in available_keys if k.type == "free"]
        paid_available = [k for k in available_keys if k.type == "paid"]

        if free_available and not force_paid:
            min_priority = min(k.priority for k in free_available)
            best_free_keys = [k for k in free_available if k.priority == min_priority]
            return random.choice(best_free_keys), target_model
        if paid_available:
            min_priority = min(k.priority for k in paid_available)
            best_paid_keys = [k for k in paid_available if k.priority == min_priority]
            return random.choice(best_paid_keys), target_model

        raise RuntimeError(f"Нет доступных ключей для {target_model}")

    def track_usage(self, key_id: str, model_name: str, tokens: int = 0) -> None:
        self.db.log_request(key_id, model_name, tokens)