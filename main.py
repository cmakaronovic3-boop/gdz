import os
import re
import ssl
import threading
import webbrowser
from html.parser import HTMLParser
from random import Random
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen

import certifi

# чтобы обложки грузились по https на Android
os.environ["SSL_CERT_FILE"] = certifi.where()

from kivy.animation import Animation
from kivy.app import App
from kivy.clock import Clock, mainthread
from kivy.core.text import Label as CoreLabel
from kivy.core.window import Window
from kivy.graphics import (ClearBuffers, ClearColor, Color, Ellipse, Fbo,
                           Point, Rectangle)
from kivy.graphics.texture import Texture
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.image import AsyncImage
from kivy.uix.button import Button
from kivy.uix.scrollview import ScrollView
from kivy.uix.textinput import TextInput
from kivy.uix.widget import Widget
from kivy.utils import platform

SITE = "https://gdz.ru"
COVERS = {}  # путь книги -> адрес обложки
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
        self.covers = {}

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "img" and self.href and "/covers/" in (a.get("src") or ""):
            self.covers.setdefault(self.href, a["src"])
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
    for href, src in parser.covers.items():
        COVERS[urlparse(urljoin(SITE + path, href)).path] = urljoin(SITE, src)
    out = {}
    for href, text in parser.found:
        url = urlparse(urljoin(SITE + path, href))
        p = url.path
        if url.netloc == "gdz.ru" and p.startswith(path) and p != path:
            slug = p.rstrip("/").split("/")[-1]
            text = " ".join(text.split())
            if not out.get(p) or (out[p] == slug and text):
                out[p] = text or slug
    depth = path.count("/")
    if depth >= 4:  # учебник: берём все номера и разделы, ничего не отсекаем
        return list(out.items())
    near = {p: t for p, t in out.items() if p.count("/") == depth + 1}
    for p, t in out.items():  # то, что есть только в глубине, тоже не теряем
        parent = "/".join(p.split("/")[:depth + 1]) + "/"
        if parent not in near and p != parent:  # раздела нет: сама ссылка
            near[p] = t
    return list(near.items())


def solutions(html):
    """Картинки решения со страницы задания: (адрес, подпись)."""
    found = {}
    for tag in re.findall(r"<img[^>]+>", html):
        src = re.search(r'src="([^"]*/attachments/images/tasks/[^"]+)"', tag)
        if src:
            alt = re.search(r'alt="([^"]*)"', tag)
            caption = alt.group(1).split(", ")[-1] if alt else "Решение"
            found.setdefault(urljoin(SITE, src.group(1)), caption)
    return list(found.items())


_dots, _round = {}, []


def round_texture():
    if not _round:
        n = 32
        data = bytearray()
        for y in range(n):
            for x in range(n):
                d = ((x - 15.5) ** 2 + (y - 15.5) ** 2) ** 0.5
                data += bytes((255, 255, 255, int(max(0, min(1, 15.5 - d)) * 255)))
        tex = Texture.create(size=(n, n), colorfmt="rgba")
        tex.blit_buffer(bytes(data), colorfmt="rgba", bufferfmt="ubyte")
        _round.append(tex)
    return _round[0]


def text_dots(text, wrap):
    """Превращает любой текст в сетку точек: (точки, ширина, высота)."""
    if (text, wrap) not in _dots:
        label = CoreLabel(text=text, font_size=16, halign="center")
        label.refresh()
        if label.texture.width > wrap:
            label = CoreLabel(text=text, font_size=16, halign="center",
                              text_size=(wrap, None))
            label.refresh()
        w, h = label.texture.size
        fbo = Fbo(size=(w, h))
        with fbo:
            ClearColor(0, 0, 0, 0)
            ClearBuffers()
            Color(1, 1, 1, 1)
            Rectangle(size=(w, h), texture=label.texture)
        fbo.draw()
        px = fbo.pixels  # строки идут снизу вверх
        points = [(x, y) for y in range(h) for x in range(w)
                  if px[(y * w + x) * 4 + 3] > 70]
        _dots[text, wrap] = points, w, h
    return _dots[text, wrap]


def paint(widget, text, color, pad=0):
    cell = dp(2.2)
    wrap = max(40, int((widget.width - pad - dp(16)) / cell))
    widget.canvas.after.clear()
    if not text:
        return 0
    points, w, h = text_dots(text, wrap)
    left = widget.center_x + pad / 2 - w * cell / 2
    bottom = widget.center_y - h * cell / 2
    flat = [v for x, y in points for v in (left + x * cell, bottom + y * cell)]
    with widget.canvas.after:
        Color(*color)
        Point(points=flat, pointsize=cell * 0.42, texture=round_texture())
    return h * cell


class DotLabel(Widget):
    def __init__(self, **kw):
        super().__init__(size_hint_y=None, height=dp(44), **kw)
        self.text = ""
        self.bind(pos=self.draw, size=self.draw)

    def show(self, text):
        self.text = text
        self.draw()

    def draw(self, *_):
        paint(self, self.text, (0.7, 0.7, 0.7, 1))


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
    def __init__(self, text, action, cover=None, **kw):
        super().__init__(text="", size_hint_y=None, height=dp(56), opacity=0,
                         background_normal="", background_down="",
                         background_color=BLACK, **kw)
        self.caption = text
        self.cover = None
        if cover:
            self.cover = AsyncImage(source=cover, size=(dp(80), dp(110)))
            self.add_widget(self.cover)
            self.height = dp(122)
        # рисуем после раскладки, иначе кнопки наезжают друг на друга
        redraw = Clock.create_trigger(self.draw, -1)
        self.bind(pos=redraw, size=redraw, state=redraw)
        self.bind(on_release=lambda *_: action())

    def draw(self, *_):
        down = self.state == "down"
        self.background_color = WHITE if down else (0.09, 0.09, 0.09, 1)
        pad = 0
        if self.cover:
            pad = dp(92)
            self.cover.pos = (self.x + dp(6), self.center_y - dp(55))
        need = paint(self, self.caption, BLACK if down else WHITE, pad) + dp(12)
        height = max(dp(122 if self.cover else 56), need)
        if abs(height - self.height) > 1:
            self.height = height


class Photo(AsyncImage):
    """Фото решения по ширине экрана; нажатие открывает его для увеличения."""

    def __init__(self, source, action, **kw):
        super().__init__(source=source, size_hint_y=None, height=dp(240), **kw)
        self.action = action
        self.bind(width=self.fit, texture=self.fit)

    def fit(self, *_):
        if self.texture and self.texture.width:
            self.height = self.width * self.texture.height / self.texture.width

    def on_touch_up(self, touch):
        moved = abs(touch.x - touch.ox) + abs(touch.y - touch.oy)
        if self.collide_point(*touch.pos) and moved < dp(10):
            self.action(self.source)
            return True
        return super().on_touch_up(touch)


class Page:
    """Страница с решением прямо внутри приложения (Android WebView)."""

    def __init__(self):
        self.web = None
        self.opened = False

    def open(self, url, bottom):
        if platform != "android":
            webbrowser.open(url)
            return
        from android.runnable import run_on_ui_thread
        from jnius import autoclass
        height = int(Window.height - bottom)
        self.opened = True

        @run_on_ui_thread
        def show():
            activity = autoclass("org.kivy.android.PythonActivity").mActivity
            Params = autoclass("android.view.ViewGroup$LayoutParams")
            self._remove()
            web = autoclass("android.webkit.WebView")(activity)
            settings = web.getSettings()
            settings.setJavaScriptEnabled(True)
            settings.setDomStorageEnabled(True)
            settings.setBuiltInZoomControls(True)
            settings.setDisplayZoomControls(False)
            settings.setUseWideViewPort(True)
            settings.setLoadWithOverviewMode(True)
            web.setWebViewClient(autoclass("android.webkit.WebViewClient")())
            web.setFocusable(False)  # кнопка «назад» остаётся у приложения
            web.loadUrl(url)
            activity.addContentView(web, Params(-1, height))
            self.web = web

        show()

    def _remove(self):
        if self.web:
            self.web.getParent().removeView(self.web)
            self.web.destroy()
            self.web = None

    def close(self):
        if not self.opened:
            return False
        from android.runnable import run_on_ui_thread
        self.opened = False
        run_on_ui_thread(self._remove)()
        return True


class GDZ(App):
    title = "ГДЗ"

    def build(self):
        Window.clearcolor = BLACK
        Window.bind(on_keyboard=self.on_key)
        self.history, self.cache, self.items = [], {}, []
        self.page = Page()
        self.path, self.job, self.token = "/", None, 0
        root = BoxLayout(orientation="vertical", padding=dp(12), spacing=dp(8))
        root.add_widget(Dots())
        self.search = TextInput(hint_text="Номер или название", multiline=False,
                                size_hint_y=None, height=dp(46),
                                background_color=(0.12, 0.12, 0.12, 1),
                                foreground_color=WHITE, cursor_color=WHITE)
        self.search.bind(text=lambda *_: self.render())
        self.search.bind(on_text_validate=self.open_first)
        root.add_widget(self.search)
        self.status = DotLabel()
        root.add_widget(self.status)
        self.box = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(6))
        self.box.bind(minimum_height=self.box.setter("height"))
        self.scroll = ScrollView()
        self.scroll.add_widget(self.box)
        root.add_widget(self.scroll)
        bar = BoxLayout(size_hint_y=None, height=dp(56), spacing=dp(6))
        for text, action in (("Назад", self.back),
                             ("Главная", self.to_home),
                             ("Страница", self.open_page)):
            button = Item(text, action)
            button.opacity = 1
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
        numbers = sum(t.isdigit() for _, t in items) > len(items) / 2
        self.search.input_type = "number" if numbers else "text"
        self.search.text = ""
        self.render()

    def matches(self):
        query = self.search.text.strip().lower()
        found = [i for i in self.items if query in i[1].lower()]
        if query:  # точное совпадение первым, потом начинающиеся с запроса
            found.sort(key=lambda i: (i[1].lower() != query,
                                      not i[1].lower().startswith(query)))
        return found

    def open_first(self, *_):
        found = self.matches()
        if self.search.text.strip() and found:
            self.go(found[0][0])

    def more(self, button, queue):
        self.box.remove_widget(button)
        self.add_batch(queue)

    def render(self):
        if self.job:
            self.job.cancel()
        self.box.clear_widgets()
        self.scroll.scroll_y = 1
        if self.items and self.items[0][0].startswith("http"):  # решение
            self.status.show("Нажми на фото, чтобы увеличить")
            for url, caption in self.items:
                label = DotLabel()
                self.box.add_widget(label)
                label.show(caption)
                self.box.add_widget(Photo(url, lambda u: self.page.open(u, dp(76))))
            return
        found = self.matches()
        self.status.show("" if found else "Ничего не найдено")
        self.add_batch(found)

    def add_batch(self, found):
        # учебники показываем все, тысячи номеров по 100
        limit = 100 if len(found) > 150 else len(found)
        queue, rest = iter(found[:limit]), found[limit:]

        def add_next(dt):
            # по одной кнопке за кадр-два: список не создаётся разом
            item = next(queue, None)
            if item is None:
                if rest:
                    more = Item("Показать ещё", lambda: self.more(more, rest))
                    more.opacity = 1
                    self.box.add_widget(more)
                return False
            path, text = item
            widget = Item(text, lambda: self.go(path), cover=COVERS.get(path))
            self.box.add_widget(widget)
            Animation(opacity=1, duration=0.35, t="out_quad").start(widget)

        self.job = Clock.schedule_interval(add_next, 0.045)

    def go(self, path, remember=True):
        self.token += 1
        if path in self.cache:
            self.done(self.token, path, self.cache[path], remember)
            return
        self.status.show("Загрузка...")
        threading.Thread(target=self.load, args=(self.token, path, remember),
                         daemon=True).start()

    def load(self, token, path, remember):
        try:
            request = Request(SITE + path, headers={"User-Agent": "Mozilla/5.0 (Android)"})
            context = ssl.create_default_context(cafile=certifi.where())
            with urlopen(request, timeout=15, context=context) as response:
                html = response.read().decode("utf-8", "replace")
            items = (path.count("/") >= 5 and solutions(html)) or children(path, html)
        except Exception:
            self.fail(token)
            return
        self.done(token, path, items, remember)

    @mainthread
    def fail(self, token):
        if token == self.token:
            self.status.show("Нет связи с сайтом")

    @mainthread
    def done(self, token, path, items, remember):
        if token != self.token:
            return
        self.status.show("")
        if not items:  # дальше разделов нет: это страница с решением
            self.page.open(SITE + path, dp(76))
            return
        self.cache[path] = items
        if remember:
            self.history.append(self.path)
        self.path = path
        self.show(items)

    def open_page(self):
        self.page.open(SITE + self.path, dp(76))

    def to_home(self):
        self.page.close()
        self.history.clear()
        self.home()

    def back(self):
        self.token += 1
        self.status.show("")
        if self.page.close():
            return
        if not self.history:
            return
        path = self.history.pop()
        if path == "/":
            self.home()
        else:
            self.go(path, remember=False)

    def on_key(self, window, key, *args):
        if key == 27 and (self.history or self.page.opened):
            self.back()
            return True
        return False


if __name__ == "__main__":
    GDZ().run()
