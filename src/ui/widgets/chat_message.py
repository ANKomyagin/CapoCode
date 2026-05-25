from textual import on
from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.events import Click
from textual.widgets import Static, Markdown, Collapsible
from textual.message import Message

from src.ui.utils import latex_to_unicode


class ChatMessage(Static):
    class VisibilityChanged(Message):
        def __init__(self, message_widget: "ChatMessage"):
            super().__init__()
            self.message_widget = message_widget

    class RollbackRequested(Message):
        def __init__(self, message_widget: "ChatMessage"):
            super().__init__()
            self.message_widget = message_widget

    DEFAULT_CSS = "ChatMessage { height: auto; }"

    def __init__(
        self,
        text: str,
        role: str = "user",
        db_id: int = None,
        ignored: bool = False,
        tool_calls: str | None = None,
        tool_call_id: str | None = None,
    ):
        super().__init__()
        self.text = text
        self.role = role
        self.db_id = db_id
        self.ignored = ignored
        self.tool_calls = tool_calls
        self.tool_call_id = tool_call_id
        self.thought_text = ""

    def compose(self) -> ComposeResult:
        with Horizontal(classes="message-row"):
            if self.role == "assistant":
                with Collapsible(title="🧠 Размышления ассистента", id="thought-block", collapsed=True):
                    yield Markdown("", id="thought-markdown")

            if self.role == "tool":
                title = "🛠️ Инструмент"
                if "**CMD" in self.text:
                    title = "💻 Команда выполнена"
                elif "**Create" in self.text:
                    title = "📁 Файл создан"
                elif "**Patch" in self.text:
                    title = "📝 Файл изменен"
                elif "**Содержимое" in self.text:
                    title = "📄 Файл прочитан"
                elif "**Результаты семантического поиска" in self.text:
                    title = "🔍 Найден код по смыслу"

                with Collapsible(title=title, collapsed=True):
                    yield Markdown(latex_to_unicode(self.text), classes=f"message-text {self.role}")
            else:
                yield Markdown(
                    latex_to_unicode(self.text),
                    id="message-markdown",
                    classes=f"message-text {self.role}",
                )

            with Horizontal(classes="actions-container"):
                if self.role == "user":
                    rollback_btn = Static("⎌", id="rollback_btn", classes="action-btn")
                    rollback_btn.tooltip = "Откатить проект и изменить запрос"
                    yield rollback_btn

                eye_icon = "🙈" if self.ignored else "👁️"
                if self.ignored:
                    self.add_class("ignored")

                eye_btn = Static(eye_icon, id="toggle_eye", classes="action-btn")
                eye_btn.tooltip = "Скрыть сообщение от нейронки"
                yield eye_btn

    def update_text(self, new_text: str) -> None:
        self.text = new_text
        self.query_one("#message-markdown", Markdown).update(latex_to_unicode(new_text))

    def update_thought(self, new_thought: str) -> None:
        self.thought_text = new_thought
        block = self.query_one("#thought-block", Collapsible)
        block.display = True
        self.query_one("#thought-markdown", Markdown).update(new_thought)

    @on(Click, "#toggle_eye")
    def toggle_visibility(self) -> None:
        self.ignored = not self.ignored
        eye = self.query_one("#toggle_eye", Static)
        if self.ignored:
            self.add_class("ignored")
            eye.update("🙈")
        else:
            self.remove_class("ignored")
            eye.update("👁️")
        self.post_message(self.VisibilityChanged(self))

    @on(Click, "#rollback_btn")
    def request_rollback(self) -> None:
        self.post_message(self.RollbackRequested(self))
