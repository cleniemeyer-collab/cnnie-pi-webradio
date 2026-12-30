"""Liest Titel und Cover vom Spotify-Empfänger (``soloist ctl trace``)."""
import json
import sys
import threading
import urllib.request

from PyQt5.QtCore import QObject, QProcess, QTimer, pyqtSignal

SOLOIST = "/usr/local/bin/soloist"
RETRY_MS = 3000
MAX_COVER_BYTES = 5 * 1024 * 1024


def _name(entity):
    return str((((entity or {}).get("decorations") or {}).get("identity") or {}).get("name") or "").strip()


def parse_item(item):
    """Liefert (Titel, Interpreten, Cover-URL) aus einem Soloist-Eintrag."""
    decorations = (item or {}).get("decorations") or {}
    artists = [_name(c.get("entity")) for c in decorations.get("creators") or ()]
    covers = {c.get("size"): c.get("url") or ""
              for c in (decorations.get("visual_identity") or {}).get("cover") or ()}
    url = next((covers[s] for s in ("large", "xlarge", "default", "small") if covers.get(s)), "")
    if not url.startswith("https://"):
        url = ""
    return _name(item), ", ".join(a for a in artists if a), url


class SpotifyStatus(QObject):
    # Leerer Titel = auf diesem Gerät ist nichts ausgewählt.
    track = pyqtSignal(str, str, str)
    cover = pyqtSignal(str, bytes)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.running = False
        self._reset()
        self.process = QProcess(self)
        self.process.setStandardErrorFile(QProcess.nullDevice())
        self.process.readyReadStandardOutput.connect(self._read)
        self.process.finished.connect(self._ended)
        self.process.errorOccurred.connect(self._ended)
        self.retry = QTimer(self)
        self.retry.setSingleShot(True)
        self.retry.timeout.connect(self._connect)

    def _reset(self):
        self.active = False
        self.item = None
        self.last = None

    def start(self):
        if not self.running:
            self.running = True
            self._reset()
            self._connect()

    def stop(self):
        self.running = False
        self.retry.stop()
        if self.process.state() != QProcess.NotRunning:
            self.process.kill()
            self.process.waitForFinished(1000)

    def _connect(self):
        if self.running and self.process.state() == QProcess.NotRunning:
            self.process.start(SOLOIST, ["ctl", "trace"])

    def _ended(self, *_):
        if self.running:
            self._reset()
            self._publish()
            self.retry.start(RETRY_MS)

    def _read(self):
        while self.process.canReadLine():
            self.handle_line(bytes(self.process.readLine()).decode("utf-8", "replace"))

    def handle_line(self, line):
        start = line.find("{")
        if not self.running or start < 0:
            return
        try:
            event = json.loads(line[start:])
        except ValueError:
            return
        if "is_active" in event:
            self.active = bool(event["is_active"])
        if event.get("logged_in") is False:
            self.item = None
        if event.get("type") in ("playback_state", "track_changed"):
            self.item = event.get("item")
        self._publish()

    def _publish(self):
        current = parse_item(self.item) if self.active and self.item else ("", "", "")
        if current == self.last:
            return
        self.last = current
        self.track.emit(*current)
        if current[2]:
            threading.Thread(target=self._load, args=(current[2],), daemon=True).start()

    def _load(self, url):
        data = b""
        try:
            with urllib.request.urlopen(url, timeout=8) as response:
                data = response.read(MAX_COVER_BYTES)
        except (OSError, ValueError) as error:
            print(f"Spotify-Cover konnte nicht geladen werden: {error}", file=sys.stderr)
        try:
            self.cover.emit(url, data)
        except RuntimeError:
            pass  # Fenster wurde inzwischen geschlossen
