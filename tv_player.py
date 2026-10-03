"""Asynchronous VLC lifecycle: SPI UI stays responsive during tuning and stop."""
from pathlib import Path
import shutil

from PyQt5.QtCore import QObject, QProcess, QProcessEnvironment, QTimer, pyqtSignal

from tv_stations import vlc_arguments

USB_SINK = "alsa_output.usb-C-Media_Electronics_Inc._USB_Advanced_Audio_Device-00.analog-stereo"


class TvPlayer(QObject):
    status = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.pending = None
        self.stopping = False
        self.closing = False
        self.video_error_reported = False
        self.process = QProcess(self)
        self.process.setProcessChannelMode(QProcess.MergedChannels)
        env = QProcessEnvironment.systemEnvironment()
        # An inherited X/Wayland window makes VLC reject its framebuffer sink.
        # Only the VLC child is headless; Qt remains on the SPI X display.
        env.remove("DISPLAY")
        env.remove("WAYLAND_DISPLAY")
        env.insert("PULSE_SINK", USB_SINK)
        self.process.setProcessEnvironment(env)
        self.process.readyReadStandardOutput.connect(self.read_output)
        self.process.finished.connect(self.finished)
        self.process.errorOccurred.connect(self.failed)
        self.kill_timer = QTimer(self)
        self.kill_timer.setSingleShot(True)
        self.kill_timer.timeout.connect(self.process.kill)
        self.black = QProcess(self)
        self.black.setProcessChannelMode(QProcess.ForwardedChannels)
        self.black.finished.connect(self.black_finished)
        self.black.errorOccurred.connect(self.black_failed)
        self.black_timer = QTimer(self)
        self.black_timer.setSingleShot(True)
        self.black_timer.timeout.connect(self.black.kill)

    def play(self, url, software_blend=False):
        if not shutil.which("cvlc"):
            self.status.emit("TV: VLC ist nicht installiert")
            return
        self.pending = (url, software_blend)
        if self.process.state() != QProcess.NotRunning:
            self.stop_process()
        elif self.black.state() == QProcess.NotRunning:
            self.start_pending()

    def start_pending(self):
        if self.pending is None or self.closing:
            return
        url, software_blend = self.pending
        self.pending = None
        self.stopping = False
        self.video_error_reported = False
        self.status.emit("TV verbindet … Bild: HDMI · Ton: USB")
        self.process.start("cvlc", vlc_arguments(url, software_blend=software_blend))

    def stop(self):
        self.pending = None
        if self.process.state() != QProcess.NotRunning:
            self.stop_process()
        elif self.black.state() == QProcess.NotRunning:
            self.clear_screen()

    def stop_process(self):
        self.stopping = True
        self.process.terminate()
        if not self.kill_timer.isActive():
            self.kill_timer.start(2000)

    def read_output(self):
        # Drain VLC output continuously, avoiding a blocked subprocess pipe.
        text = bytes(self.process.readAllStandardOutput()).decode("utf-8", "replace")
        if "video output creation failed" in text and not self.video_error_reported:
            self.video_error_reported = True
            print("TV: VLC konnte die HDMI-Videoausgabe nicht erstellen", flush=True)
            self.status.emit("TV: HDMI-Videoausgabe fehlgeschlagen")
        if "Your input can't be opened" in text or "cannot open" in text.lower():
            self.status.emit("TV-Stream konnte nicht geöffnet werden")

    def failed(self, error):
        if error == QProcess.FailedToStart:
            self.kill_timer.stop()
            self.status.emit("TV: VLC konnte nicht gestartet werden")
            self.clear_screen()

    def finished(self, code, _status):
        self.kill_timer.stop()
        if not self.stopping and not self.closing:
            self.status.emit("TV-Wiedergabe beendet" if code == 0 else "TV-Wiedergabefehler")
        self.clear_screen()

    def clear_screen(self):
        if self.closing or self.black.state() != QProcess.NotRunning:
            return
        try:
            width, height = map(int, Path("/sys/class/graphics/fb0/virtual_size").read_text().strip().split(","))
        except (OSError, ValueError):
            self.status.emit("HDMI-Framebuffer ist nicht verfügbar")
            self.start_pending()
            return
        self.black.start("gst-launch-1.0", [
            "-q", "videotestsrc", "num-buffers=1", "pattern=black", "!",
            f"video/x-raw,width={width},height={height},framerate=25/1", "!",
            "videoconvert", "!", "fbdevsink", "device=/dev/fb0", "sync=false",
        ])
        self.black_timer.start(3000)

    def black_finished(self, code, _status):
        self.black_timer.stop()
        if code != 0:
            self.status.emit("HDMI konnte nicht auf Schwarz gesetzt werden")
        self.start_pending()

    def black_failed(self, error):
        if error == QProcess.FailedToStart:
            self.black_timer.stop()
            self.status.emit("HDMI-Schwarzbild konnte nicht gestartet werden")
            self.start_pending()

    def shutdown(self):
        self.pending = None
        self.stop()
        if self.process.state() != QProcess.NotRunning:
            if not self.process.waitForFinished(2000):
                self.process.kill()
                self.process.waitForFinished(1000)
        if self.black.state() != QProcess.NotRunning:
            if not self.black.waitForFinished(3000):
                self.black.kill()
                self.black.waitForFinished(1000)
        self.closing = True
        self.kill_timer.stop()
        self.black_timer.stop()
