import asyncio
import json
import os
import platform
import time
import re
import difflib
from pathlib import Path

from textual import events, on, work
from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical, ScrollableContainer
from textual.message import Message
from textual.screen import ModalScreen
from textual.theme import Theme
from textual.widget import Widget
from textual.widgets import (
    Header,
    Footer,
    DirectoryTree,
    Static,
    Label,
    ListView,
    ListItem,
    Button,
    Tab,
    TabbedContent,
    TabPane,
    TextArea,
    Markdown,
)
from textual.widgets._tabbed_content import ContentTab
from textual.binding import Binding
from textual.events import Click
from litellm import token_counter

from src.agent.llm_client import LLMClient
from src.agent.rag_engine import RagEngine
from src.agent.shadow_git import ShadowGit
from src.agent.tools import apply_patch_in_memory, execute_terminal_command
from src.config.models import TaskCategory
from src.database.db import DatabaseManager
from src.ui.settings_screen import SettingsScreen
from src.ui.widgets.chat_message import ChatMessage
from src.ui.widgets.chat_input import CapoTextArea


class ConfirmScreen(ModalScreen[bool]):
    DEFAULT_CSS = """
    ConfirmScreen {
        align: center middle;
    }
    #confirm-dialog {
        width: 50;
        height: auto;
        padding: 1 2;
        border: thick $primary;
        background: $surface;
    }
    #confirm-dialog Static {
        margin-bottom: 1;
    }
    #confirm-buttons {
        height: auto;
        align: right middle;
    }
    """

    BINDINGS = [Binding("escape", "dismiss", "Закрыть", show=False)]

    def __init__(self, title: str, message: str):
        super().__init__()
        self._title = title
        self._message = message

    def compose(self) -> ComposeResult:
        with Vertical(id="confirm-dialog"):
            yield Static(self._title, classes="confirm-title")
            yield Static(self._message)
            with Horizontal(id="confirm-buttons"):
                yield Button("Удалить", variant="error", id="confirm-yes")
                yield Button("Отмена", id="confirm-no")

    @on(Button.Pressed, "#confirm-yes")
    def _confirm(self) -> None:
        self.dismiss(True)

    @on(Button.Pressed, "#confirm-no")
    def _cancel(self) -> None:
        self.dismiss(False)

    def action_dismiss(self) -> None:
        self.dismiss(False)


class ToolConfirmScreen(ModalScreen[bool]):
    """Окно подтверждения выполнения команды в терминале."""

    DEFAULT_CSS = """
    ToolConfirmScreen { align: center middle; }
    #tool-dialog { width: 60; height: auto; padding: 1 2; border: thick $warning; background: $surface; }
    .cmd-text { color: $success; text-style: bold; margin: 1 0; }
    #tool-buttons { height: auto; align: right middle; }
    """

    BINDINGS = [Binding("escape", "dismiss", "Отмена", show=False)]

    def __init__(self, command: str):
        super().__init__()
        self.command = command

    def compose(self) -> ComposeResult:
        with Vertical(id="tool-dialog"):
            yield Static("⚠️ ИИ хочет выполнить команду:", classes="confirm-title")
            yield Static(f"> {self.command}", classes="cmd-text")
            with Horizontal(id="tool-buttons"):
                yield Button("Выполнить (Enter)", variant="success", id="tool-yes")
                yield Button("Отказать (Esc)", variant="error", id="tool-no")

    @on(Button.Pressed, "#tool-yes")
    def _confirm(self) -> None:
        self.dismiss(True)

    @on(Button.Pressed, "#tool-no")
    def _cancel(self) -> None:
        self.dismiss(False)

    def action_dismiss(self) -> None:
        self.dismiss(False)


class DiffConfirmScreen(ModalScreen[bool]):
    """Окно просмотра Diff перед применением изменений от ИИ."""

    DEFAULT_CSS = """
    DiffConfirmScreen { align: center middle; }
    #diff-dialog { width: 80%; height: 80%; padding: 1 2; border: thick $accent; background: $surface; }
    #diff-scroll { height: 1fr; margin: 1 0; border: solid $primary; overflow: auto; }
    #diff-buttons { height: auto; align: right middle; }
    """

    BINDINGS = [Binding("escape", "dismiss", "Отмена", show=False)]

    def __init__(self, path: str, old_content: str, new_content: str):
        super().__init__()
        self.path = path
        self.old_content = old_content
        self.new_content = new_content

    def compose(self) -> ComposeResult:
        diff_lines = list(
            difflib.unified_diff(
                self.old_content.splitlines(keepends=True),
                self.new_content.splitlines(keepends=True),
                fromfile=f"a/{self.path}",
                tofile=f"b/{self.path}",
                n=3,
            )
        )
        diff_text = "".join(diff_lines) if diff_lines else "Файлы идентичны"

        with Vertical(id="diff-dialog"):
            yield Static(f"⚠️ ИИ предлагает изменения в: {self.path}", classes="confirm-title")
            with ScrollableContainer(id="diff-scroll"):
                yield Markdown(f"```diff\n{diff_text}\n```")
            with Horizontal(id="diff-buttons"):
                yield Button("Применить Diff", variant="success", id="diff-yes")
                yield Button("Отклонить", variant="error", id="diff-no")

    @on(Button.Pressed, "#diff-yes")
    def _confirm(self) -> None:
        self.dismiss(True)

    @on(Button.Pressed, "#diff-no")
    def _cancel(self) -> None:
        self.dismiss(False)

    def action_dismiss(self) -> None:
        self.dismiss(False)


class SaveConfirmScreen(ModalScreen[str | None]):
    """Диалог: сохранить / не сохранять / отмена."""

    DEFAULT_CSS = """
    SaveConfirmScreen { align: center middle; }
    #save-dialog { width: 55; height: auto; padding: 1 2; border: thick $warning; background: $surface; }
    #save-dialog Static { margin-bottom: 1; }
    #save-buttons { height: auto; align: right middle; }
    """

    BINDINGS = [Binding("escape", "dismiss_cancel", "Отмена", show=False)]

    def __init__(self, title: str, message: str):
        super().__init__()
        self._title = title
        self._message = message

    def compose(self) -> ComposeResult:
        with Vertical(id="save-dialog"):
            yield Static(self._title, classes="confirm-title")
            yield Static(self._message)
            with Horizontal(id="save-buttons"):
                yield Button("Сохранить", variant="success", id="save-yes")
                yield Button("Не сохранять", id="save-discard")
                yield Button("Отмена", variant="error", id="save-cancel")

    @on(Button.Pressed, "#save-yes")
    def _save(self) -> None:
        self.dismiss("save")

    @on(Button.Pressed, "#save-discard")
    def _discard(self) -> None:
        self.dismiss("discard")

    @on(Button.Pressed, "#save-cancel")
    def _cancel(self) -> None:
        self.dismiss("cancel")

    def action_dismiss_cancel(self) -> None:
        self.dismiss("cancel")


class EditorTabbedContent(TabbedContent):
    """TabbedContent с кнопкой закрытия (эмуляция show_close_button для Textual 8.x)."""

    class TabClosed(Message):
        """Вкладка закрыта по клику на ×."""

        ALLOW_SELECTOR_MATCH = {"pane"}

        def __init__(self, tabbed_content: "EditorTabbedContent", pane: TabPane) -> None:
            self.tabbed_content = tabbed_content
            self.pane = pane
            super().__init__()

        @property
        def control(self) -> "EditorTabbedContent":
            return self.tabbed_content

    def __init__(
        self,
        *titles,
        show_close_button: bool = True,
        **kwargs,
    ):
        self._show_close_button = show_close_button
        super().__init__(*titles, **kwargs)

    @on(events.Click)
    def _on_tab_click(self, event: events.Click) -> None:
        if not self._show_close_button:
            return

        widget = event.widget
        if not isinstance(widget, Tab) or not widget.id:
            return
        if not widget.id.startswith(ContentTab._PREFIX):
            return

        close_width = 2
        if event.x < max(0, widget.size.width - close_width):
            return

        pane_id = ContentTab.sans_prefix(widget.id)
        try:
            pane = self.get_pane(pane_id)
        except (ValueError, Exception):
            return

        self.post_message(self.TabClosed(self, pane))
        event.stop()


class CapoCodeUI(App):
    CSS_PATH = "styles.tcss"

    BINDINGS = [
        Binding("ctrl+q", "quit", "Выход"),
        Binding("ctrl+b", "toggle_sidebar", "Файлы"),
        Binding("ctrl+d", "toggle_dark", "Смена темы"),
        Binding("ctrl+n", "new_chat", "Новый чат", show=True),
        Binding("ctrl+delete", "delete_current_chat", "Удалить чат", show=True),
        Binding("ctrl+w", "close_current_tab", "Закрыть вкладку", show=True),
        Binding("ctrl+s", "save_current_file", "Сохранить", show=True),
        Binding("ctrl+left", "resize_sidebar_left", "Уменьшить панель", show=False),
        Binding("ctrl+right", "resize_sidebar_right", "Увеличить панель", show=False),
        Binding("ctrl+g", "ring_bell", "Сигнал", show=False),
        Binding("ctrl+o", "open_settings", "Настройки", show=True),
        Binding("ctrl+p", "command_palette", "Команды"),
    ]

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.llm_client = LLMClient()
        self.db = DatabaseManager()
        self.shadow_git = ShadowGit()
        self.rag_engine = RagEngine(self.db, self.llm_client.router)
        self.current_chat_id = None
        self.current_leaf_id = None
        self._modified_files: dict[str, bool] = {}
        self._tab_to_path: dict[str, str] = {}
        self.active_ai_worker = None

    _PLACEHOLDER_TEXTS = frozenset({
        "🔄 *Думаю...*",
        "🔄 *Анализирую результаты команд...*",
    })

    @staticmethod
    def _safe_id(prefix: str, name: str) -> str:
        """Превращает имя файла в допустимый идентификатор Textual."""
        safe = re.sub(r"[^a-zA-Z0-9_-]", "-", name)
        return f"{prefix}-{safe}"

    def _find_editor_tab_pane(self, widget: Widget) -> TabPane | None:
        for node in widget.ancestors_with_self:
            if not isinstance(node, TabPane) or not node.id:
                continue
            try:
                self.query_one("#editor-tabs", TabbedContent).get_pane(node.id)
                return node
            except (ValueError, Exception):
                continue
        return None

    def _update_tab_label(self, tab_id: str) -> None:
        tabs = self.query_one("#editor-tabs", TabbedContent)
        file_path = self._tab_to_path.get(tab_id)
        if not file_path:
            return
        name = Path(file_path).name
        modified = self._modified_files.get(tab_id, False)
        label = f"{name}{' *' if modified else ''}"
        if isinstance(tabs, EditorTabbedContent) and tabs._show_close_button:
            label += " ×"
        tabs.get_tab(tab_id).label = label

    def _save_tab_content(self, tab_id: str) -> bool:
        """Сохраняет вкладку на диск. Возвращает True при успехе."""
        tabs = self.query_one("#editor-tabs", TabbedContent)
        file_path = self._tab_to_path.get(tab_id)
        if not file_path:
            return False
        try:
            pane = tabs.get_pane(tab_id)
            textarea = pane.query_one(TextArea)
            Path(file_path).write_text(textarea.text, encoding="utf-8")
            self._modified_files[tab_id] = False
            self._update_tab_label(tab_id)
            return True
        except Exception:
            return False

    def _cleanup_tab(self, tab_id: str) -> None:
        self._modified_files.pop(tab_id, None)
        self._tab_to_path.pop(tab_id, None)

    def _do_close_tab(self, tab_id: str) -> None:
        tabs = self.query_one("#editor-tabs", TabbedContent)
        tabs.remove_pane(tab_id)
        self._cleanup_tab(tab_id)

    def _close_editor_tab(self, tab_id: str | None = None) -> None:
        """Закрывает вкладку с подтверждением при несохранённых изменениях."""
        tabs = self.query_one("#editor-tabs", TabbedContent)
        if tab_id is None:
            tab_id = tabs.active
        if not tab_id:
            return

        if self._modified_files.get(tab_id, False):
            file_name = Path(self._tab_to_path.get(tab_id, tab_id)).name

            def on_result(result: str | None) -> None:
                if result == "save":
                    self._save_tab_content(tab_id)
                    self._do_close_tab(tab_id)
                elif result == "discard":
                    self._do_close_tab(tab_id)

            self.push_screen(
                SaveConfirmScreen(
                    "Несохранённые изменения",
                    f"Файл «{file_name}» был изменён. Сохранить перед закрытием?",
                ),
                callback=on_result,
            )
        else:
            self._do_close_tab(tab_id)

    def action_close_current_tab(self) -> None:
        """Закрыть активную вкладку (Ctrl+W)."""
        self._close_editor_tab()

    def action_save_current_file(self) -> None:
        """Сохранить текущий файл (Ctrl+S)."""
        tabs = self.query_one("#editor-tabs", TabbedContent)
        if tabs.active:
            self._save_tab_content(tabs.active)
            self.update_status_bar()

    @on(EditorTabbedContent.TabClosed, "#editor-tabs")
    def on_tab_closed(self, event: EditorTabbedContent.TabClosed) -> None:
        """Закрыть вкладку по клику на ×."""
        if event.pane.id:
            self._close_editor_tab(event.pane.id)

    @on(TextArea.Changed, "#editor-tabs")
    def on_editor_text_changed(self, event: TextArea.Changed) -> None:
        """Отмечает файл редактора как изменённый."""
        pane = self._find_editor_tab_pane(event.text_area)
        if pane is None or not pane.id:
            return
        self._modified_files[pane.id] = True
        self._update_tab_label(pane.id)

    def _build_messages_payload(self, exclude: ChatMessage | None = None) -> list[dict]:
        chat_area = self.query_one("#chat-area")
        messages = []

        system_os = platform.system()
        custom_prompt = self.llm_client.router.config.custom_system_prompt

        base_prompt = (
            f"Ты — умный терминальный ИИ-ассистент CapoCode. Ты запущен на: {system_os}. "
            f"Используй команды терминала строго под эту ОС (На Windows: dir, type, copy). "
            f"Если нужно изменить код, используй read_file и patch_file (SEARCH/REPLACE). "
            f"Для поиска по смыслу кода используй semantic_code_search.\n\n"
            f"КРИТИЧЕСКИ ВАЖНО: ТЕБЕ СТРОГО ЗАПРЕЩЕНО ЧИТАТЬ ИЛИ ИЗМЕНЯТЬ ФАЙЛЫ `capocode.db`, "
            f"`usage_state.json` И СОДЕРЖИМОЕ ПАПКИ `.capocode_state/`. ЭТО СЛОМАЕТ СИСТЕМУ!"
        )

        if custom_prompt:
            final_prompt = f"{base_prompt}\n\n[Инструкции для текущего проекта]:\n{custom_prompt}"
        else:
            final_prompt = base_prompt

        messages.append({"role": "system", "content": final_prompt})

        for msg in chat_area.query(ChatMessage):
            if msg == exclude or msg.ignored or msg.role == "system":
                continue
            if msg.text.strip() in self._PLACEHOLDER_TEXTS and not msg.tool_calls:
                continue
            if not msg.text.strip() and not msg.tool_calls:
                continue

            content = msg.text or ""
            if msg.tool_calls and content.strip() in self._PLACEHOLDER_TEXTS:
                content = ""
            payload = {"role": msg.role, "content": content}
            if msg.tool_calls:
                payload["tool_calls"] = json.loads(msg.tool_calls)
            if msg.tool_call_id:
                payload["tool_call_id"] = msg.tool_call_id
            messages.append(payload)

        return messages

    def action_open_settings(self) -> None:
        """Открывает окно настроек."""
        current_perms = self.llm_client.router.config.tool_permissions
        current_prompt = self.llm_client.router.config.custom_system_prompt

        def on_settings_saved(result: dict | None) -> None:
            if result:
                self.llm_client.router.save_app_settings(
                    result["permissions"],
                    result["custom_prompt"],
                )
                self._sync_external_changes()
                self.notify("Настройки успешно сохранены!", severity="success")

        self.push_screen(
            SettingsScreen(current_perms, current_prompt),
            callback=on_settings_saved,
        )

    def _sync_external_changes(self) -> None:
        """Сканирует папку на ручные изменения и сохраняет их в историю чата (только git)."""
        if not self.shadow_git.available or not self.current_chat_id:
            return

        commit_hash = self.shadow_git.commit_if_dirty("Ручные внешние изменения")
        if not commit_hash:
            return

        new_id = self.db.add_message(
            self.current_chat_id,
            "system",
            "",
            parent_id=self.current_leaf_id,
            commit_hash=commit_hash,
        )
        self.current_leaf_id = new_id

        self.notify("Внешние изменения сохранены в историю проекта", severity="information")

    def _reload_tree(self) -> None:
        """Обновляет дерево файлов слева."""
        try:
            self.query_one("#file-tree", DirectoryTree).reload()
        except Exception:
            pass

    def _reload_editor_tabs(self) -> None:
        """Перечитывает открытые вкладки с диска после git checkout."""
        try:
            tabs = self.query_one("#editor-tabs", TabbedContent)
            for pane in tabs.panes:
                path = self._tab_to_path.get(pane.id)
                if path and Path(path).exists():
                    try:
                        new_content = Path(path).read_text(encoding="utf-8")
                        textarea = pane.query_one(TextArea)
                        textarea.text = new_content
                        self._modified_files[pane.id] = False
                        self._update_tab_label(pane.id)
                    except Exception:
                        pass
        except Exception:
            pass

    def load_chats_list(self, select_chat_id: int | None = None) -> None:
        """Загружает список чатов из БД в ListView без использования ID."""
        chat_list = self.query_one("#chat-list", ListView)
        chat_list.clear()

        chats = self.db.get_all_chats()
        for chat_id, title, created_at in chats:
            display_title = f"{title}  ({created_at[:10]})"
            item = ListItem(Label(display_title))
            item.data = {"chat_id": chat_id}
            chat_list.append(item)

        if select_chat_id is not None:
            for idx, item in enumerate(chat_list.children):
                if item.data.get("chat_id") == select_chat_id:
                    chat_list.index = idx
                    break
        elif chats:
            chat_list.index = 0

    def switch_to_chat(self, chat_id: int):
        """Переключает интерфейс на выбранный чат (активная ветка дерева)."""
        if self.current_chat_id and self.current_chat_id != chat_id:
            self._sync_external_changes()

        self.current_chat_id = chat_id
        self.current_leaf_id = self.db.get_chat_leaf_id(chat_id)

        chat_area = self.query_one("#chat-area")
        for child in list(chat_area.children):
            child.remove()

        last_hash = None
        if self.current_leaf_id:
            messages = self.db.get_message_path(self.current_leaf_id)
            for msg in reversed(messages):
                if msg[7]:
                    last_hash = msg[7]
                    break
            for (
                msg_id,
                role,
                content,
                ignored,
                tool_calls,
                tool_call_id,
                _parent_id,
                _commit_hash,
            ) in messages:
                if role == "system":
                    continue
                msg_widget = ChatMessage(
                    content,
                    role=role,
                    db_id=msg_id,
                    ignored=bool(ignored),
                    tool_calls=tool_calls,
                    tool_call_id=tool_call_id,
                )
                chat_area.mount(msg_widget)

        chat_area.scroll_end(animate=False)
        self.update_status_bar()

        if last_hash:
            self.shadow_git.checkout(last_hash)
            self._reload_tree()
            self._reload_editor_tabs()

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True, name="CapoCode")
        with Horizontal(id="main-container"):
            with Vertical(id="sidebar"):
                yield DirectoryTree("./", id="file-tree")
                yield Static("📋 Чаты", classes="sidebar-header")
                yield ListView(id="chat-list")
            with Vertical(id="editor-area"):
                yield EditorTabbedContent(id="editor-tabs", show_close_button=True)
            with Vertical(id="chat-container"):
                yield ScrollableContainer(id="chat-area")
                with Vertical(id="input-container"):
                    yield Static("", id="status-bar")
                    with Horizontal():
                        yield CapoTextArea(id="chat-input")
                        yield Static("➤", id="send-btn", classes="send-btn")
        yield Footer()

    @on(DirectoryTree.FileSelected)
    def open_file_in_tab(self, event: DirectoryTree.FileSelected) -> None:
        path = event.path
        if not path.is_file():
            return

        tabs = self.query_one("#editor-tabs", TabbedContent)
        tab_id = self._safe_id("tab", path.name)
        textarea_id = self._safe_id("textarea", path.name)

        if tab_id in self._tab_to_path:
            tabs.active = tab_id
            return

        try:
            tabs.get_pane(tab_id)
            tabs.active = tab_id
            self._tab_to_path[tab_id] = str(path.resolve())
            return
        except Exception:
            pass

        try:
            content = path.read_text(encoding="utf-8")
        except Exception:
            return

        ext = path.suffix.lower()
        lang = (
            "python"
            if ext == ".py"
            else "json"
            if ext == ".json"
            else "markdown"
            if ext == ".md"
            else "text"
        )

        text_area = TextArea(text=content, language=lang, id=textarea_id)
        pane = TabPane(path.name, text_area, id=tab_id)
        tabs.add_pane(pane)
        tabs.active = tab_id
        self._tab_to_path[tab_id] = str(path.resolve())
        self._modified_files[tab_id] = False
        self._update_tab_label(tab_id)

    def on_mount(self) -> None:
        # Регистрируем темы (как у тебя и было)...
        self.register_theme(
            Theme(name="tokyo-night", primary="#7aa2f7", background="#1a1b26", surface="#24283b", foreground="#c0caf5",
                  accent="#7aa2f7", success="#9ece6a", secondary="#bb9af7", error="#f7768e", warning="#e0af68"))
        self.register_theme(
            Theme(name="nord", primary="#88c0d0", background="#2e3440", surface="#3b4252", foreground="#eceff4",
                  accent="#88c0d0", success="#a3be8c", secondary="#81a1c1", error="#bf616a", warning="#ebcb8b"))
        self.theme = "tokyo-night"

        if not self.shadow_git.available:
            self.notify("Git не найден. Функции отката недоступны.", severity="warning")

        self.run_worker(self.rag_engine.index_project, thread=True)

        self.load_chats_list()
        chats = self.db.get_all_chats()
        if chats:
            self.current_chat_id = chats[0][0]
            self.current_leaf_id = self.db.get_chat_leaf_id(self.current_chat_id)
            self._sync_external_changes()
            self.switch_to_chat(self.current_chat_id)
        else:
            self.action_new_chat()

    def on_unmount(self) -> None:
        """Даём время на закрытие соединений перед выходом."""
        try:
            asyncio.get_running_loop()
            time.sleep(0.1)
        except RuntimeError:
            pass

    # def action_command_palette(self) -> None:
    #     self.push_screen(CommandPalette())

    # ... (Оставь методы action_toggle_dark, action_toggle_sidebar, resize_sidebar_left/right без изменений) ...
    def action_quit(self) -> None:
        dirty = [tid for tid, modified in self._modified_files.items() if modified]
        if not dirty:
            self.exit()
            return

        def on_result(result: str | None) -> None:
            if result == "save":
                for tab_id in dirty:
                    self._save_tab_content(tab_id)
                self.exit()
            elif result == "discard":
                self.exit()

        self.push_screen(
            SaveConfirmScreen(
                "Несохранённые изменения",
                f"Есть {len(dirty)} несохранённых вкладок. Сохранить все перед выходом?",
            ),
            callback=on_result,
        )

    def action_toggle_dark(self) -> None:
        self.theme = "nord" if self.theme == "tokyo-night" else "tokyo-night"

    def action_toggle_sidebar(self) -> None:
        sidebar = self.query_one("#sidebar")
        sidebar.display = not sidebar.display

    def action_resize_sidebar_left(self) -> None:
        sidebar = self.query_one("#sidebar")
        if sidebar.display:
            sidebar.styles.width = max(15, int(sidebar.styles.width.value) - 3)

    def action_resize_sidebar_right(self) -> None:
        sidebar = self.query_one("#sidebar")
        if sidebar.display:
            sidebar.styles.width = min(80, int(sidebar.styles.width.value) + 3)

    def update_status_bar(self) -> None:
        """Пересчитывает токены и обновляет панель статуса."""
        chat_area = self.query_one("#chat-area")
        all_messages = []
        active_messages = []

        # Собираем данные из интерфейса
        for msg in chat_area.query(ChatMessage):
            content = msg.text.strip()
            if content and content not in self._PLACEHOLDER_TEXTS:
                all_messages.append({"role": msg.role, "content": content})
                if not msg.ignored:
                    active_messages.append({"role": msg.role, "content": content})

        # Считаем токены. Используем gpt-3.5-turbo просто как универсальный счетчик для примерной оценки
        total_tokens = token_counter(model="gpt-3.5-turbo", messages=all_messages) if all_messages else 0
        active_tokens = token_counter(model="gpt-3.5-turbo", messages=active_messages) if active_messages else 0

        strategy_info = self.llm_client.router.get_current_strategy_info()

        status_bar = self.query_one("#status-bar", Static)
        status_bar.update(f"Токены: {total_tokens} (Активные: {active_tokens})  |  Стратегия: {strategy_info}")

    @on(ChatMessage.VisibilityChanged)
    def handle_visibility_change(self, event: ChatMessage.VisibilityChanged) -> None:
        """Срабатывает при нажатии на глазик."""
        msg_widget = event.message_widget
        # Обновляем в БД, если сообщение уже было сохранено
        if msg_widget.db_id:
            self.db.update_message_ignored(msg_widget.db_id, msg_widget.ignored)

        # Пересчитываем токены
        self.update_status_bar()

    @on(ChatMessage.RollbackRequested)
    def handle_rollback_request(self, event: ChatMessage.RollbackRequested) -> None:
        self._sync_external_changes()

        msg_widget = event.message_widget
        if msg_widget.role != "user" or not msg_widget.db_id:
            return

        target_msg_id = msg_widget.db_id
        source_chat_id = self.current_chat_id
        if not source_chat_id or not self.current_leaf_id:
            return

        msg_path = self.db.get_message_path(self.current_leaf_id)
        target_msg_data = next((m for m in msg_path if m[0] == target_msg_id), None)

        if not target_msg_data:
            self.notify(
                "Невозможно откатиться: сообщение не в текущей ветке.",
                severity="error",
            )
            return

        parent_id = target_msg_data[6]
        user_text = target_msg_data[2]

        def confirm(confirmed: bool | None) -> None:
            if not confirmed:
                return
            try:
                new_title = (
                    f"Форк: {self.db.get_chat_title(source_chat_id)} "
                    f"(до #{target_msg_id})"
                )

                if parent_id:
                    new_chat_id = self.db.fork_chat(
                        source_chat_id, parent_id, new_title
                    )
                else:
                    new_chat_id = self.db.create_chat(new_title)

                self.load_chats_list(select_chat_id=new_chat_id)
                self.switch_to_chat(new_chat_id)
                self.query_one("#chat-input", CapoTextArea).text = user_text
                self.notify(
                    "Проект откачен. Текст готов к редактированию.",
                    severity="success",
                )
            except Exception as e:
                self.notify(f"Ошибка при создании ветки: {e}", severity="error")

        self.push_screen(
            ConfirmScreen(
                "Откатить и изменить?",
                "Проект вернется к моменту до отправки этого запроса.\n"
                "Запрос появится в поле ввода.",
            ),
            callback=confirm,
        )

    def _set_generating_state(self, is_generating: bool) -> None:
        btn = self.query_one("#send-btn", Static)
        if is_generating:
            btn.update("⏹")
            btn.tooltip = "Прервать генерацию"
        else:
            btn.update("➤")
            btn.tooltip = "Отправить запрос"

    @on(CapoTextArea.Submitted)
    def handle_user_message(self, event: CapoTextArea.Submitted) -> None:
        if self.active_ai_worker and self.active_ai_worker.is_running:
            self.active_ai_worker.cancel()
            self._set_generating_state(False)
            self.notify("Генерация прервана пользователем", severity="warning")
            return

        user_text = event.text
        self.process_chat(user_text)

    @on(Click, "#send-btn")
    def send_button_pressed(self) -> None:
        if self.active_ai_worker and self.active_ai_worker.is_running:
            self.active_ai_worker.cancel()
            self._set_generating_state(False)
            self.notify("Генерация прервана пользователем", severity="warning")
            return

        input_box = self.query_one("#chat-input", CapoTextArea)
        text = input_box.text.strip()
        if text:
            self.process_chat(text)
            input_box.text = ""

    @on(ListView.Selected, "#chat-list")
    def on_chat_selected(self, event: ListView.Selected) -> None:
        item = event.item
        if item and hasattr(item, "data") and "chat_id" in item.data:
            self.switch_to_chat(item.data["chat_id"])

    def process_chat(self, user_text: str):
        """Основная логика чата с сохранением в БД."""
        self._sync_external_changes()

        chat_area = self.query_one("#chat-area")

        if not self.current_chat_id:
            title = user_text[:30] + "..." if len(user_text) > 30 else user_text
            self.current_chat_id = self.db.create_chat(title)
            self.load_chats_list(select_chat_id=self.current_chat_id)

        user_msg_id = self.db.add_message(
            self.current_chat_id,
            "user",
            user_text,
            parent_id=self.current_leaf_id,
        )
        self.current_leaf_id = user_msg_id
        chat_area.mount(ChatMessage(user_text, role="user", db_id=user_msg_id))

        if self.current_chat_id:
            chat_title = self.db.get_chat_title(self.current_chat_id)
            if chat_title == "Новый чат":
                new_title = user_text[:30] + "..." if len(user_text) > 30 else user_text
                self.db.update_chat_title(self.current_chat_id, new_title)
                self.load_chats_list(select_chat_id=self.current_chat_id)

        # 3. Выводим загрушку для ИИ
        ai_msg_widget = ChatMessage("🔄 *Думаю...*", role="assistant")
        chat_area.mount(ai_msg_widget)
        chat_area.scroll_end(animate=True)

        messages = self._build_messages_payload(exclude=ai_msg_widget)
        self.update_status_bar()

        self._set_generating_state(True)
        self.active_ai_worker = self.fetch_ai_response(ai_msg_widget, messages)

    def action_new_chat(self) -> None:
        """Создаёт новый чат."""
        self.current_chat_id = self.db.create_chat("Новый чат")
        commit_hash = self.shadow_git.commit_if_dirty("Начальное состояние чата")
        if commit_hash:
            self.current_leaf_id = self.db.add_message(
                self.current_chat_id,
                "system",
                "Начало чата",
                commit_hash=commit_hash,
            )
        else:
            self.current_leaf_id = None
        chat_area = self.query_one("#chat-area")
        for child in list(chat_area.children):
            child.remove()
        self.update_status_bar()
        self.load_chats_list(select_chat_id=self.current_chat_id)

    def action_delete_current_chat(self) -> None:
        """Запрашивает подтверждение и удаляет текущий чат."""
        if self.current_chat_id is None:
            return

        def confirm(confirmed: bool | None) -> None:
            if confirmed:
                self._delete_current_chat()

        self.push_screen(
            ConfirmScreen(
                "Удалить текущий чат?",
                "Это действие нельзя отменить.",
            ),
            callback=confirm,
        )

    def _delete_current_chat(self) -> None:
        """Удаляет текущий чат из БД, чистит Git и обновляет интерфейс."""
        chat_id = self.current_chat_id
        if chat_id is None:
            return

        self.db.delete_chat(chat_id)
        self.shadow_git.prune()

        self.current_chat_id = None
        self.current_leaf_id = None
        self.load_chats_list()
        chats = self.db.get_all_chats()
        if chats:
            self.switch_to_chat(chats[0][0])
        else:
            self.action_new_chat()
        self.update_status_bar()

    @work
    async def fetch_ai_response(self, ai_msg_widget: ChatMessage, messages: list) -> None:
        chat_area = self.query_one("#chat-area")
        full_text = ""
        full_thought = ""
        tool_calls_data = None

        if not ai_msg_widget.db_id:
            ai_msg_widget.db_id = self.db.add_message(
                self.current_chat_id,
                "assistant",
                "",
                parent_id=self.current_leaf_id,
            )
            self.current_leaf_id = ai_msg_widget.db_id

        try:
            async for chunk in self.llm_client.stream_chat(messages, TaskCategory.PLANNING):
                if chunk["type"] == "thought":
                    full_thought += chunk["data"]
                    ai_msg_widget.update_thought(full_thought)
                    chat_area.scroll_end(animate=False)
                elif chunk["type"] == "content":
                    full_text += chunk["data"]
                    ai_msg_widget.update_text(full_text)
                    chat_area.scroll_end(animate=False)
                elif chunk["type"] == "tool_calls":
                    tool_calls_data = chunk["data"]
                elif chunk["type"] == "error":
                    full_text += chunk["data"]
                    ai_msg_widget.update_text(full_text)

            json_tools = json.dumps(tool_calls_data) if tool_calls_data else None
            ai_msg_widget.tool_calls = json_tools
            self.db.update_message_content(ai_msg_widget.db_id, full_text, json_tools)

            if tool_calls_data:
                self._handle_tools_chain(list(tool_calls_data), ai_msg_widget)
                return

        except asyncio.CancelledError:
            full_text += "\n\n⛔ *Генерация прервана пользователем.*"
            ai_msg_widget.update_text(full_text)
            self.db.update_message_content(ai_msg_widget.db_id, full_text, None)
        except Exception:
            pass

        self._set_generating_state(False)
        self.update_status_bar()

    def _handle_tools_chain(self, tool_calls: list, ai_msg_widget: ChatMessage) -> None:
        if not tool_calls:
            chat_area = self.query_one("#chat-area")
            new_ai_msg = ChatMessage("🔄 *Анализирую результаты команд...*", role="assistant")
            chat_area.mount(new_ai_msg)
            chat_area.scroll_end(animate=True)
            messages = self._build_messages_payload(exclude=new_ai_msg)
            self._set_generating_state(True)
            self.active_ai_worker = self.fetch_ai_response(new_ai_msg, messages)
            return

        tc = tool_calls.pop(0)
        func_name = tc["function"]["name"]
        try:
            args = json.loads(tc["function"]["arguments"] or "{}")
        except json.JSONDecodeError:
            args = {}

        def is_forbidden(target: str) -> bool:
            lower = target.lower()
            return (
                "capocode.db" in lower
                or ".capocode_state" in lower
                or "usage_state.json" in lower
            )

        target_param = (
            args.get("command", "")
            if func_name == "run_terminal_command"
            else args.get("path", "")
        )
        if is_forbidden(target_param):
            result_msg = (
                "**[БЛОКИРОВКА СИСТЕМЫ]**: Вам строго запрещено взаимодействовать "
                "с файлами базы данных и теневого Git!"
            )
            self._save_and_mount_tool(result_msg, tc["id"])
            self._handle_tools_chain(tool_calls, ai_msg_widget)
            return

        permission = self.llm_client.router.config.tool_permissions.get(func_name, "ask")

        if permission == "deny":
            self._save_and_mount_tool(
                f"**[{func_name}]**: Отклонено (инструмент запрещен в настройках).",
                tc["id"],
            )
            self._handle_tools_chain(tool_calls, ai_msg_widget)
            return

        if func_name == "run_terminal_command":
            cmd = args.get("command", "")

            if permission == "allow":
                res = execute_terminal_command(cmd)
                self._save_and_mount_tool(f"**CMD `{cmd}`:**\n```\n{res}\n```", tc["id"])
                self._handle_tools_chain(tool_calls, ai_msg_widget)
            else:

                def on_confirm(confirmed: bool | None) -> None:
                    res = (
                        execute_terminal_command(cmd)
                        if confirmed
                        else "[Пользователь запретил]"
                    )
                    self._save_and_mount_tool(f"**CMD `{cmd}`:**\n```\n{res}\n```", tc["id"])
                    self._handle_tools_chain(tool_calls, ai_msg_widget)

                self.push_screen(ToolConfirmScreen(cmd), callback=on_confirm)

        elif func_name == "read_file":
            path = args.get("path", "")

            def perform_read():
                try:
                    with open(path, encoding="utf-8") as f:
                        content = f.read()
                    return f"**Содержимое `{path}`:**\n```python\n{content}\n```"
                except Exception as e:
                    return f"[Ошибка чтения]: {str(e)}"

            if permission == "allow":
                self._save_and_mount_tool(perform_read(), tc["id"])
                self._handle_tools_chain(tool_calls, ai_msg_widget)
            else:

                def on_read_confirm(confirmed: bool | None) -> None:
                    res = perform_read() if confirmed else "[Пользователь запретил чтение]"
                    self._save_and_mount_tool(res, tc["id"])
                    self._handle_tools_chain(tool_calls, ai_msg_widget)

                self.push_screen(
                    ConfirmScreen("Чтение файла", f"ИИ хочет прочитать:\n{path}"),
                    callback=on_read_confirm,
                )

        elif func_name == "patch_file":
            path = args.get("path", "")
            patch = args.get("patch", "")

            if not os.path.exists(path):
                self._save_and_mount_tool(f"[Ошибка]: Файл {path} не существует.", tc["id"])
                self._handle_tools_chain(tool_calls, ai_msg_widget)
                return

            with open(path, encoding="utf-8") as f:
                old_content = f.read()

            try:
                new_content = apply_patch_in_memory(old_content, patch)
            except Exception as e:
                self._save_and_mount_tool(
                    f"**ОШИБКА ПАТЧА:**\n```\n{str(e)}\n```\n"
                    "Попробуйте прочитать файл заново и отправить точный патч.",
                    tc["id"],
                )
                self._handle_tools_chain(tool_calls, ai_msg_widget)
                return

            def write_patched_file() -> str:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(new_content)
                try:
                    self.query_one(
                        f"#{self._safe_id('textarea', Path(path).name)}",
                        TextArea,
                    ).text = new_content
                    resolved = str(Path(path).resolve())
                    for tab_id, tab_path in self._tab_to_path.items():
                        if tab_path == resolved:
                            self._modified_files[tab_id] = False
                            self._update_tab_label(tab_id)
                            break
                except Exception:
                    pass
                self.run_worker(self.rag_engine.index_project, thread=True)
                return f"[Успех] Файл {path} пропатчен."

            if permission == "allow":
                res = write_patched_file()
                self._save_and_mount_tool(f"**Patch `{path}`:** {res}", tc["id"])
                self._handle_tools_chain(tool_calls, ai_msg_widget)
            else:

                def on_diff_confirm(confirmed: bool | None) -> None:
                    if confirmed:
                        res = write_patched_file()
                    else:
                        res = "[Отклонено пользователем]"
                    self._save_and_mount_tool(f"**Patch `{path}`:** {res}", tc["id"])
                    self._handle_tools_chain(tool_calls, ai_msg_widget)

                self.push_screen(
                    DiffConfirmScreen(path, old_content, new_content),
                    callback=on_diff_confirm,
                )

        elif func_name == "semantic_code_search":
            query = args.get("query", "")
            permission = self.llm_client.router.config.tool_permissions.get(
                "semantic_code_search", "allow"
            )

            if permission == "deny":
                self._save_and_mount_tool(
                    "**[semantic_code_search]**: Отклонено (инструмент запрещен в настройках).",
                    tc["id"],
                )
                self._handle_tools_chain(tool_calls, ai_msg_widget)
            else:
                self._run_semantic_search(query, tc["id"], tool_calls, ai_msg_widget)

        else:
            self._handle_tools_chain(tool_calls, ai_msg_widget)

    @work
    async def _run_semantic_search(
        self,
        query: str,
        tool_id: str,
        tool_calls: list,
        ai_msg_widget: ChatMessage,
    ) -> None:
        result = await self.rag_engine.search(query)
        self._save_and_mount_tool(result, tool_id)
        self._handle_tools_chain(tool_calls, ai_msg_widget)

    def _save_and_mount_tool(self, content: str, tool_id: str) -> None:
        db_id = self.db.add_message(
            self.current_chat_id,
            "tool",
            content,
            tool_call_id=tool_id,
            parent_id=self.current_leaf_id,
        )
        self.current_leaf_id = db_id

        commit_hash = self.shadow_git.commit_if_dirty(f"Tool {tool_id}")
        if commit_hash:
            self.db.update_message_commit(db_id, commit_hash)

        self._reload_tree()

        chat_area = self.query_one("#chat-area")
        chat_area.mount(
            ChatMessage(content, role="tool", db_id=db_id, tool_call_id=tool_id)
        )
        chat_area.scroll_end(animate=True)
