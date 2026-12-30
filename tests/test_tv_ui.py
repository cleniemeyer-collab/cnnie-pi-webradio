"""Offscreen UI transitions without accessing streams, services or sound devices."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import unittest
from unittest.mock import MagicMock, patch

try:
    from PyQt5.QtWidgets import QApplication
    from PyQt5.QtCore import QProcess
    import webradio
except ImportError:
    webradio = None


@unittest.skipIf(webradio is None, 'Qt/GStreamer unavailable')
class TvUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        records = [{'id': 'radio1', 'name': 'Radio', 'audio_url': 'https://example.test/radio',
                    'logo_file': '', 'startup': True}]
        self.gst = MagicMock()
        self.gst.get_bus.return_value.pop.return_value = None
        patches = [patch.dict(os.environ, {'WEBRADIO_START_WEB_PLAYER': '0'}),
                   patch.object(webradio, 'StationStore'),
                   patch.object(webradio, 'RadioAdminServer'),
                   patch.object(webradio.Gst.ElementFactory, 'make', return_value=self.gst),
                   patch.object(webradio.RadioWindow, 'set_bluetooth_enabled', return_value=True),
                   patch.object(webradio.RadioWindow, 'set_lms_enabled', return_value=True),
                   patch.object(webradio.RadioWindow, 'set_spotify_enabled', return_value=True),
                   patch.object(webradio.SpotifyStatus, '_connect')]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        webradio.StationStore.return_value.list_stations.return_value = records
        self.window = webradio.RadioWindow()
        for name in ('play', 'stop', 'shutdown'):
            p = patch.object(self.window.tv_player, name)
            p.start()
            self.addCleanup(p.stop)
        self.tv = [{'id': 'tv1', 'name': 'Das Erste', 'audio_url': 'rtsp://host/tv',
                    'logo_file': 'logos/tv/das_erste.png'}]
        p = patch.object(webradio, 'load_tv_stations', return_value=self.tv)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(self.window.close)

    def test_tv_selection_preserves_radio_and_disables_slideshow(self):
        w = self.window
        w.toggle_tv()
        self.assertEqual(w.mode, 'tv')
        self.assertFalse(w.idle_timer.isActive())
        self.assertFalse(w.slideshow_button.isEnabled())
        w.start_selected_station()
        w.tv_player.play.assert_called_once_with('rtsp://host/tv', software_blend=False)
        self.assertEqual(w.mode, 'tv')
        w.reload_stations()
        self.assertEqual(w.station_records, self.tv)
        w.toggle_mode()
        self.assertEqual(w.mode, 'radio')
        self.assertEqual(w.stations[0][0], 'Radio')
        self.assertTrue(w.slideshow_button.isEnabled())
        w.tv_player.stop.assert_called_once()

    def test_radio_waits_for_vlc_exit(self):
        w = self.window
        w.toggle_tv()
        with patch.object(w.tv_player.process, 'state', return_value=QProcess.Running):
            w.leave_tv()
            self.assertTrue(w.tv_resume_timer.isActive())
        w.resume_radio_after_tv()
        self.assertEqual(w.mode, 'radio')

    def test_tv_failure_keeps_radio(self):
        with patch.object(webradio, 'load_tv_stations', side_effect=OSError('missing')):
            self.window.toggle_tv()
        self.assertEqual(self.window.mode, 'radio')
        self.assertFalse(self.window.tv_button.isChecked())

    def test_tv_stations_button_does_not_open_browser(self):
        self.window.toggle_tv()
        with patch.object(webradio.QDesktopServices, 'openUrl') as open_url:
            self.window.open_station_selection()
            open_url.assert_not_called()
