from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.events import Click
from textual.screen import ModalScreen
from textual.widgets import (
    Input,
    ListView,
    ListItem,
    Label,
)


class CommandItem(ListItem):

    def __init__(self, title: str, action: str):
        super().__init__(
            Label(title),
            classes="command-item"
        )
        self.title = title
        self.action_name = action


class CommandPalette(ModalScreen):

    BINDINGS = [
        Binding("escape", "close", "Закрыть", show=False),
        Binding("ctrl+p", "close", "Закрыть", show=False),
        Binding("enter", "submit", "Выбрать", show=False),
    ]

    COMMANDS = [
        ("Файлы", "toggle_sidebar"),
        ("Сменить тему", "toggle_dark"),
        ("Выход", "quit"),
    ]

    def action_submit(self) -> None:

        command_list = self.query_one(ListView)

        item = command_list.highlighted_child

        if item is None:
            return

        self.dismiss()

        self.app.call_after_refresh(
            lambda: self.app.run_action(item.action_name)
        )

    def compose(self) -> ComposeResult:

        with Vertical(id="command-dialog"):

            yield Input(
                placeholder="Введите команду...",
                id="command-input"
            )

            yield ListView(
                *[
                    CommandItem(title, action)
                    for title, action in self.COMMANDS
                ],
                id="command-list",
            )

    def on_mount(self) -> None:

        command_list = self.query_one(ListView)

        command_list.index = 0
        command_list.focus()

    def action_close(self) -> None:
        self.dismiss()

    @on(Input.Changed)
    def filter_commands(self, event: Input.Changed) -> None:

        query = event.value.lower()

        command_list = self.query_one(ListView)

        command_list.clear()

        filtered = [
            (title, action)
            for title, action in self.COMMANDS
            if query in title.lower()
        ]

        for title, action in filtered:

            command_list.append(
                CommandItem(title, action)
            )

        if filtered:
            command_list.index = 0

    @on(ListView.Selected)
    def run_selected_command(
            self,
            event: ListView.Selected
    ) -> None:

        item = event.item

        if item is None:
            return

        self.dismiss()

        self.app.call_after_refresh(
            lambda: self.app.run_action(item.action_name)
        )

    @on(Click, ".command-item")
    def run_clicked_command(self, event: Click) -> None:

        item = event.widget

        if isinstance(item, CommandItem):

            self.app.run_action(item.action_name)

            self.dismiss()