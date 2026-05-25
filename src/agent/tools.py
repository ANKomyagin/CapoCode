import re
import subprocess

TOOLS_SCHEMA = [
    {
        "type": "function",
        "function": {
            "name": "run_terminal_command",
            "description": "Выполняет команду в терминале (shell).",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string"},
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": (
                "Читает содержимое файла целиком. "
                "Используй ТОЛЬКО если точно знаешь имя файла."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Путь к файлу"},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "patch_file",
            "description": (
                "Изменяет существующий файл с помощью SEARCH/REPLACE блоков. "
                "Идеально для точечных правок.\n"
                "Формат параметра patch:\n"
                "<<<<<<< SEARCH\n"
                "старый код\n"
                "=======\n"
                "новый код\n"
                ">>>>>>> REPLACE\n"
                "Блок SEARCH должен ТОЧНО совпадать с кодом в файле!"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "patch": {"type": "string"},
                },
                "required": ["path", "patch"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "semantic_code_search",
            "description": (
                "Выполняет поиск по смыслу кода проекта. "
                "Используй, если не знаешь, в каком файле искать логику, методы или переменные."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": (
                            "Поисковый запрос, например 'где логика отката'"
                        ),
                    },
                },
                "required": ["query"],
            },
        },
    },
]


def apply_patch_in_memory(original_content: str, patch_content: str) -> str:
    """Применяет SEARCH/REPLACE патч к строке. Возвращает новый текст или ValueError."""
    pattern = re.compile(
        r"<<<<<<< SEARCH\n(.*?)\n=======\n(.*?)\n>>>>>>> REPLACE",
        re.DOTALL,
    )
    blocks = pattern.findall(patch_content)

    if not blocks:
        raise ValueError(
            "Не найдено блоков <<<<<<< SEARCH ... ======= ... >>>>>>> REPLACE"
        )

    new_content = original_content
    for search_text, replace_text in blocks:
        if search_text not in new_content:
            raise ValueError(
                f"Блок SEARCH не найден в файле. Вы пытались найти:\n{search_text[:100]}..."
            )
        new_content = new_content.replace(search_text, replace_text, 1)

    return new_content


def execute_terminal_command(command: str) -> str:
    """Выполняет команду ОС и возвращает её вывод."""
    try:
        result = subprocess.run(
            command, shell=True, capture_output=True, timeout=60
        )
        raw_output = result.stdout + result.stderr

        if not raw_output.strip():
            return "[Команда выполнена успешно, вывода нет]"

        try:
            out = raw_output.decode("utf-8")
        except UnicodeDecodeError:
            try:
                out = raw_output.decode("cp866")
            except UnicodeDecodeError:
                out = raw_output.decode("cp1251", errors="replace")

        if len(out) > 4000:
            return out[-4000:] + "\n...[ВЫВОД ОБРЕЗАН]"
        return out
    except subprocess.TimeoutExpired:
        return "[Ошибка: Превышено время ожидания выполнения (timeout)]"
    except Exception as e:
        return f"[Ошибка выполнения]: {str(e)}"
