from textual.binding import Binding
from textual.message import Message
from textual.widgets import TextArea


class CapoTextArea(TextArea):

    BINDINGS = [
        Binding("ctrl+e", "submit", "Send", show=False),
    ]

    class Submitted(Message):

        def __init__(self, text: str):
            super().__init__()
            self.text = text

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.show_line_numbers = False

    def action_submit(self) -> None:
        text = self.text.strip()

        if text:
            self.post_message(self.Submitted(text))
            self.text = ""