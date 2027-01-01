"""U1 측정: 누름, 화면 전환, 입력, 필터 변경을 브라우저 이벤트로 센다."""

from dataclasses import dataclass, field
from urllib.parse import urlsplit

COUNT = """
addEventListener("click", (event) => {
    if (event.isTrusted) window.tally("press", event.target.closest("a,button,label,input")?.textContent ?? "");
}, true);
addEventListener("input", (event) => {
    if (event.isTrusted && event.target.type !== "checkbox") window.tally("typed", "");
}, true);
"""


@dataclass
class Tally:
    """start()부터 센다. 로그인과 로그아웃은 넣지 않는다."""

    page: object
    presses: list[str] = field(default_factory=list)
    screens: int = 0
    typed: int = 0
    running: bool = False
    path: str = ""

    def __post_init__(self):
        self.page.expose_binding("tally", self._event)
        self.page.add_init_script(COUNT)
        self.page.on("framenavigated", self._moved)

    def _event(self, _, kind, text):
        if self.running and kind == "press":
            self.presses.append(text.strip())
        elif self.running:
            self.typed += 1

    def _moved(self, frame):
        path = urlsplit(frame.url).path
        if self.running and path != self.path:
            self.screens += 1
        self.path = path

    def start(self):
        self.path = urlsplit(self.page.url).path
        self.running = True

    def stop(self):
        self.running = False

    def reset(self):
        self.presses, self.screens, self.typed = [], 0, 0
        self.start()
