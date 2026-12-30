"""Diashow auf dem HDMI-Ausgang; der Touchscreen und der Ton bleiben unberührt."""
import sys
from pathlib import Path

from PyQt5.QtCore import QObject, QProcess, QRect, Qt, QTimer
from PyQt5.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter

FRAMEBUFFER = "/dev/fb0"
FRAMEBUFFER_INFO = Path("/sys/class/graphics/fb0")
CAPTION_INTERVAL_MS = 2000
RETRY_MS = 30000
MARGIN = 40  # Fernseher schneiden den Rand gern ab
BAR_HEIGHT = 130


class HdmiSlideshow(QObject):
    """``new_loader`` liefert einen Bildlader, ``caption`` (Text, Cover-Pixmap oder None)."""

    def __init__(self, new_loader, caption, parent=None):
        super().__init__(parent)
        self.new_loader = new_loader
        self.caption = caption
        self.running = False
        self.loader = None
        self.loaders = set()
        self.photo = None
        self.info = ""
        self.shown_caption = None
        self.size = None
        self.caption_timer = QTimer(self)
        self.caption_timer.timeout.connect(self.refresh_caption)
        self.retry_timer = QTimer(self)
        self.retry_timer.setSingleShot(True)
        self.retry_timer.timeout.connect(self.load)

    def start(self):
        """Startet die Diashow; False, wenn HDMI nicht nutzbar ist."""
        if self.running:
            return True
        try:
            width, height = map(int, (FRAMEBUFFER_INFO / "virtual_size").read_text().split(","))
            depth = int((FRAMEBUFFER_INFO / "bits_per_pixel").read_text())
            stride = int((FRAMEBUFFER_INFO / "stride").read_text())
        except (OSError, ValueError) as error:
            print(f"HDMI-Diashow: Bildausgang nicht lesbar: {error}", file=sys.stderr)
            return False
        if depth != 32 or stride != width * 4:
            print(f"HDMI-Diashow: Bildformat {depth} Bit nicht unterstützt", file=sys.stderr)
            return False
        self.size = (width, height)
        self.photo = None
        self.info = "Fotos werden geladen …"
        self.shown_caption = None
        self.running = True
        if not self.render():
            self.running = False
            return False
        self.wake_output()
        self.caption_timer.start(CAPTION_INTERVAL_MS)
        self.load()
        return True

    @staticmethod
    def wake_output():
        """Baut die HDMI-Verbindung neu auf, falls der Fernseher zwischendurch aus war."""
        QProcess.startDetached("sh", [
            "-c", "vcgencmd display_power 0; sleep 1; vcgencmd display_power 1"])

    def load(self):
        if not self.running or self.loader is not None:
            return
        loader = self.new_loader()
        loader.image_received.connect(
            lambda data, info, current=loader: self.show_photo(current, data, info))
        loader.finished.connect(lambda current=loader: self.loader_finished(current))
        self.loader = loader
        self.loaders.add(loader)
        loader.start()

    def reload(self):
        """Lädt die Fotos neu, etwa nach einer anderen Albumauswahl."""
        if not self.running:
            return
        self.retry_timer.stop()
        loader, self.loader = self.loader, None
        if loader is not None:
            loader.stop()
        self.photo = None
        self.info = "Fotos werden geladen …"
        self.render()
        self.load()

    def navigate(self, direction):
        if self.running and self.loader is not None:
            self.loader.navigate(direction)

    def loader_finished(self, loader):
        self.loaders.discard(loader)
        loader.deleteLater()
        if self.loader is loader:
            self.loader = None
            if self.running:
                if self.photo is None:
                    self.info = "Fotos konnten nicht geladen werden, neuer Versuch folgt"
                    self.render()
                self.retry_timer.start(RETRY_MS)

    def stop(self):
        """Beendet die Diashow und macht den Fernseher schwarz."""
        if not self.running:
            return
        self.running = False
        self.caption_timer.stop()
        self.retry_timer.stop()
        loader, self.loader = self.loader, None
        if loader is not None:
            loader.stop()
        self.photo = None
        black = QImage(*self.size, QImage.Format_RGB32)
        black.fill(Qt.black)
        self.write(black)

    def shutdown(self):
        self.stop()
        for loader in tuple(self.loaders):
            loader.wait(31000)

    def show_photo(self, loader, data, info):
        if not self.running or loader is not self.loader:
            return
        image = QImage.fromData(data)
        if image.isNull():
            return
        self.photo = image.scaled(*self.size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        info = info if isinstance(info, dict) else {}
        self.info = " · ".join(info[key] for key in ("date", "location") if info.get(key))
        self.render()

    def refresh_caption(self):
        text, cover = self.caption()
        if (text, cover.cacheKey() if cover else None) != self.shown_caption:
            self.render()

    def render(self):
        width, height = self.size
        text, cover = self.caption()
        self.shown_caption = (text, cover.cacheKey() if cover else None)
        frame = QImage(width, height, QImage.Format_RGB32)
        frame.fill(Qt.black)
        painter = QPainter(frame)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        if self.photo is not None:
            painter.drawImage((width - self.photo.width()) // 2,
                              (height - self.photo.height()) // 2, self.photo)
        if text or self.info:
            top = height - BAR_HEIGHT
            painter.fillRect(0, top, width, BAR_HEIGHT, QColor(0, 0, 0, 150))
            left = MARGIN
            if cover:
                small = cover.scaled(96, 96, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                painter.drawPixmap(left, top + 6, small)
                left += small.width() + 20
            space = width - left - MARGIN
            for line, y, line_height, size, color in (
                (text, top + 8, 50, 34, "#ffffff"),
                (self.info, top + 58, 36, 22, "#c5ccda"),
            ):
                font = QFont("DejaVu Sans")
                font.setPixelSize(size)
                painter.setFont(font)
                painter.setPen(QColor(color))
                painter.drawText(QRect(left, y, space, line_height), Qt.AlignLeft | Qt.AlignVCenter,
                                 QFontMetrics(font).elidedText(line, Qt.ElideRight, space))
        painter.end()
        return self.write(frame)

    @staticmethod
    def write(image):
        bits = image.constBits()
        bits.setsize(image.byteCount())
        try:
            with open(FRAMEBUFFER, "r+b", buffering=0) as target:
                view = memoryview(bytes(bits))
                while view:
                    view = view[target.write(view):]
        except OSError as error:
            print(f"HDMI-Diashow: Ausgabe fehlgeschlagen: {error}", file=sys.stderr)
            return False
        return True
