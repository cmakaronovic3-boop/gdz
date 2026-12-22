import ssl
import threading
import webbrowser
from html.parser import HTMLParser
from random import Random
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen

import certifi
from kivy.animation import Animation
from kivy.app import App
from kivy.clock import Clock, mainthread
from kivy.core.window import Window
from kivy.graphics import Color, Ellipse
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.scrollview import ScrollView
from kivy.uix.textinput import TextInput
from kivy.uix.widget import Widget
from kivy.utils import platform

SITE = "https://gdz.ru"
BLACK, WHITE = (0, 0, 0, 1), (1, 1, 1, 1)
FONT = {
    "Г": ("11111", "10000", "10000", "10000", "10000", "10000", "10000"),
    "Д": ("00110", "01010", "01010", "01010", "01010", "11111", "10001"),
    "З": ("01110", "10001", "00001", "00110", "00001", "10001", "01110"),
}


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.found, self.href, self.text, self.title = [], None, [], ""

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "a" and a.get("href"):
            self.href, self.text = a["href"], []
            self.title = a.get("title") or ""

    def handle_data(self, data):
        if self.href and data.strip():
            self.text.append(data.strip())

    def handle_endtag(self, tag):
        if tag == "a" and self.href:
            self.found.append((self.href, " ".join(self.text) or self.title))
            self.href = None


def children(path, html):
    parser = Links()
    parser.feed(html)
    out = {}
    for href, text in parser.found:
        url = urlparse(urljoin(SITE + path, href))
        p = url.path
        if url.netloc == "gdz.ru" and p.startswith(path) and p != path:
            out.setdefault(p, text or p.rstrip("/").split("/")[-1])
    depth = path.count("/") + 1
    near = {p: t for p, t in out.items() if p.count("/") == depth}
    return list((near or out).items())


def open_url(url):
    if platform == "android":
        from jnius import autoclass
        Intent = autoclass("android.content.Intent")
        Uri = autoclass("android.net.Uri")
        activity = autoclass("org.kivy.android.PythonActivity").mActivity
        activity.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
    else:
        webbrowser.open(url)


class Dots(Widget):
    """Заголовок ГДЗ: точки слетаются на места («россыпь»)."""

    def __init__(self, **kw):
        super().__init__(size_hint_y=None, height=dp(90), **kw)
        rnd = Random(3)
        self.points = []
        for i, ch in enumerate("ГДЗ"):
            for y, row in enumerate(FONT[ch]):
                for x, bit in enumerate(row):
                    if bit == "1":
                        self.points.append((i * 6 + x, 6 - y, rnd.random(), rnd.random()))
        self.t = 0
        self.bind(pos=self.draw, size=self.draw)
        Clock.schedule_interval(self.tick, 1 / 60)

    def tick(self, dt):
        self.t = min(1.8, self.t + dt)
        self.draw()
        return self.t < 1.8

    def draw(self, *_):
        cell = dp(10)
        left = self.center_x - cell * 17 / 2
        self.canvas.clear()
        with self.canvas:
            for n, (x, y, rx, ry) in enumerate(self.points):
                k = max(0, min(1, self.t - n * 0.012))
                k = 1 - (1 - k) ** 3
                sx, sy = self.x + rx * self.width, self.y + ry * self.height
                Color(1, 1, 1, k)
                Ellipse(pos=(sx + (left + x * cell - sx) * k,
                             sy + (self.y + dp(10) + y * cell - sy) * k),
                        size=(cell * 0.8 * k, cell * 0.8 * k))


class Item(Button):
    def __init__(self, text, action, **kw):
        super().__init__(text=text, size_hint_y=None, height=dp(56), opacity=0,
                         background_normal="", background_down="",
                         background_color=BLACK, color=WHITE,
                         halign="center", valign="middle", **kw)
        self.bind(size=lambda w, s: setattr(w, "text_size", (s[0] - dp(24), s[1])))
        self.bind(state=self.invert, on_release=lambda *_: action())

    def invert(self, _, state):
        down = state == "down"
        self.background_color = WHITE if down else (0.09, 0.09, 0.09, 1)
        self.color = BLACK if down else WHITE


class GDZ(App):
    title = "ГДЗ"

    def build(self):
        Window.clearcolor = BLACK
        Window.bind(on_keyboard=self.on_key)
        self.history, self.cache, self.items = [], {}, []
        self.path, self.job, self.token = "/", None, 0
        root = BoxLayout(orientation="vertical", padding=dp(12), spacing=dp(8))
        root.add_widget(Dots())
        self.search = TextInput(hint_text="Поиск в списке", multiline=False,
                                size_hint_y=None, height=dp(46),
                                background_color=(0.12, 0.12, 0.12, 1),
                                foreground_color=WHITE, cursor_color=WHITE)
        self.search.bind(text=lambda *_: self.render())
        root.add_widget(self.search)
        self.status = Label(size_hint_y=None, height=dp(26), color=(0.6, 0.6, 0.6, 1))
        root.add_widget(self.status)
        self.box = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(6))
        self.box.bind(minimum_height=self.box.setter("height"))
        self.scroll = ScrollView()
        self.scroll.add_widget(self.box)
        root.add_widget(self.scroll)
        bar = BoxLayout(size_hint_y=None, height=dp(56), spacing=dp(6))
        for text, action in (("Назад", self.back),
                             ("Открыть на сайте", lambda: open_url(SITE + self.path))):
            button = Item(text, action)
            button.opacity = 1
            button.invert(None, "normal")
            bar.add_widget(button)
        root.add_widget(bar)
        self.home()
        return root

    def home(self):
        self.token += 1
        self.path = "/"
        self.show([(f"/class-{n}/", f"{n} класс") for n in range(1, 12)])

    def show(self, items):
        self.items = items
        self.search.text = ""
        self.render()

    def render(self):
        if self.job:
            self.job.cancel()
        self.box.clear_widgets()
        self.scroll.scroll_y = 1
        query = self.search.text.lower()
        queue = iter([i for i in self.items if query in i[1].lower()])
        self.status.text = ""

        def add_next(dt):
            # по одной кнопке за кадр-два: список не создаётся разом
            item = next(queue, None)
            if item is None:
                return False
            path, text = item
            widget = Item(text, lambda: self.go(path))
            widget.invert(None, "normal")
            self.box.add_widget(widget)
            Animation(opacity=1, duration=0.35, t="out_quad").start(widget)

        self.job = Clock.schedule_interval(add_next, 0.045)

    def go(self, path, remember=True):
        self.token += 1
        if path in self.cache:
            self.done(self.token, path, self.cache[path], remember)
            return
        self.status.text = "Загрузка..."
        threading.Thread(target=self.load, args=(self.token, path, remember),
                         daemon=True).start()

    def load(self, token, path, remember):
        try:
            request = Request(SITE + path, headers={"User-Agent": "Mozilla/5.0 (Android)"})
            context = ssl.create_default_context(cafile=certifi.where())
            with urlopen(request, timeout=15, context=context) as response:
                items = children(path, response.read().decode("utf-8", "replace"))
        except Exception:
            self.fail(token)
            return
        self.done(token, path, items, remember)

    @mainthread
    def fail(self, token):
        if token == self.token:
            self.status.text = "Не загрузилось. Проверь интернет"

    @mainthread
    def done(self, token, path, items, remember):
        if token != self.token:
            return
        self.status.text = ""
        if not items:  # дальше разделов нет: это страница с решением
            open_url(SITE + path)
            return
        self.cache[path] = items
        if remember:
            self.history.append(self.path)
        self.path = path
        self.show(items)

    def back(self):
        if not self.history:
            return
        path = self.history.pop()
        if path == "/":
            self.home()
        else:
            self.go(path, remember=False)

    def on_key(self, window, key, *args):
        if key == 27 and self.history:
            self.back()
            return True
        return False


if __name__ == "__main__":
    GDZ().run()
