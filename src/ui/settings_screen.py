from textual import on
from textual.app import ComposeResult
from textual.containers import Vertical, Horizontal
from textual.events import Click
from textual.screen import ModalScreen
from textual.widgets import Button, Static, Label, Select, TextArea, TabbedContent, TabPane
from textual.binding import Binding


class SettingsScreen(ModalScreen[dict]):
    """Окно настроек CapoCode."""

    DEFAULT_CSS = """
    SettingsScreen { align: center middle; }
    #settings-dialog {
        width: 80%;
        height: 80%;
        padding: 1 2;
        border: thick $primary;
        background: $surface;
    }
    #dialog-header {
        height: auto;
        margin-bottom: 1;
        border-bottom: solid $primary;
    }
    #dialog-title {
        width: 1fr;
        text-style: bold;
    }
    #close-btn {
        width: 3;
        height: 1;
        content-align: center middle;
    }
    #close-btn:hover {
        background: $error;
        color: $text;
    }
    .settings-row {
        height: auto;
        margin-bottom: 1;
    }
    .settings-label {
        width: 1fr;
        content-align: left middle;
    }
    .settings-select {
        width: 30;
    }
    #settings-buttons {
        height: auto;
        align: right middle;
        margin-top: 1;
        border-top: solid $primary;
        padding-top: 1;
    }
    """

    BINDINGS = [Binding("escape", "dismiss_cancel", "Закрыть")]

    def __init__(self, current_permissions: dict, current_prompt: str):
        super().__init__()
        self.current_permissions = current_permissions
        self.current_prompt = current_prompt

        self.options = [
            ("Спрашивать (Ask)", "ask"),
            ("Разрешать (Allow)", "allow"),
            ("Запретить (Deny)", "deny"),
        ]

    def compose(self) -> ComposeResult:
        with Vertical(id="settings-dialog"):
            # Заголовок с крестиком
            with Horizontal(id="dialog-header"):
                yield Static("⚙️ Настройки CapoCode", id="dialog-title")
                yield Static("✕", id="close-btn")

            with TabbedContent():
                with TabPane("🛠️ Инструменты"):
                    with Vertical():
                        yield Label(
                            "Настройка автономности ИИ. Осторожно с 'Allow' для терминала!",
                            classes="cmd-text",
                        )

                        with Horizontal(classes="settings-row"):
                            yield Label("Команды терминала (run_terminal_command):", classes="settings-label")
                            yield Select(
                                self.options,
                                value=self.current_permissions.get("run_terminal_command", "ask"),
                                id="perm_term",
                                classes="settings-select",
                            )

                        with Horizontal(classes="settings-row"):
                            yield Label("Чтение файлов (read_file):", classes="settings-label")
                            yield Select(
                                self.options,
                                value=self.current_permissions.get("read_file", "allow"),
                                id="perm_read",
                                classes="settings-select",
                            )

                        with Horizontal(classes="settings-row"):
                            yield Label("Патч файлов (patch_file):", classes="settings-label")
                            yield Select(
                                self.options,
                                value=self.current_permissions.get(
                                    "patch_file",
                                    self.current_permissions.get("write_file", "ask"),
                                ),
                                id="perm_patch",
                                classes="settings-select",
                            )

                with TabPane("🧠 Системный Промпт"):
                    yield Label(
                        "Этот текст добавляется к базовому промпту (инструкции для конкретного проекта):"
                    )
                    yield TextArea(self.current_prompt, id="custom_prompt_area")

                with TabPane("🤖 Модели (В разработке)"):
                    yield Label(
                        "\nЗдесь будет выбор дефолтных моделей, стратегий и пресетов...\n\n"
                        "(Пока настраивается в config.json)",
                        classes="cmd-text",
                    )

            with Horizontal(id="settings-buttons"):
                yield Button("Сохранить", variant="success", id="settings-save")
                yield Button("Отмена", variant="error", id="settings-cancel")

    def _save_and_dismiss(self) -> None:
        """Собрать настройки и закрыть окно, передав результат."""
        new_perms = {
            "run_terminal_command": self.query_one("#perm_term", Select).value,
            "read_file": self.query_one("#perm_read", Select).value,
            "patch_file": self.query_one("#perm_patch", Select).value,
        }
        new_prompt = self.query_one("#custom_prompt_area", TextArea).text
        self.dismiss({"permissions": new_perms, "custom_prompt": new_prompt})

    @on(Button.Pressed, "#settings-save")
    def _save(self) -> None:
        self._save_and_dismiss()

    @on(Button.Pressed, "#settings-cancel")
    def _cancel(self) -> None:
        self.dismiss(None)

    @on(Click, "#close-btn")
    def _close_with_save(self) -> None:
        """Нажатие на крестик → сохранить настройки и закрыть."""
        self._save_and_dismiss()

    def action_dismiss_cancel(self) -> None:
        """Escape → закрыть без сохранения."""
        self.dismiss(None)