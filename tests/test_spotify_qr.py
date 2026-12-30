"""Quelle Spotify und QR-Knopf, ohne Dienste oder Ton anzufassen."""
import json
import unittest
from unittest.mock import patch
from tests import test_tv_ui
webradio = test_tv_ui.webradio


@unittest.skipIf(webradio is None, 'Qt/GStreamer unavailable')
class SpotifyQrTests(unittest.TestCase):
    setUpClass = test_tv_ui.TvUiTests.__dict__['setUpClass']
    setUp = test_tv_ui.TvUiTests.setUp

    def test_source_cycle_and_spotify_service(self):
        w = self.window
        with patch.object(w, 'start_mpd'), patch.object(w, 'stop_mpd'), \
                patch.object(w, 'update_lms_status'):
            seen = []
            for _ in range(5):
                w.set_spotify_enabled.reset_mock()
                w.toggle_mode()
                seen.append(w.mode)
                calls = [c.args[0] for c in w.set_spotify_enabled.call_args_list]
                self.assertEqual(calls, {'spotify': [True], 'bluetooth': [False]}.get(w.mode, []))
        self.assertEqual(seen, ['mpd', 'lms', 'spotify', 'bluetooth', 'radio'])

    def test_station_and_tv_stop_spotify(self):
        w = self.window
        for action in (w.start_selected_station, w.toggle_tv):
            w.mode = 'spotify'
            w.set_spotify_enabled.reset_mock()
            action()
            w.set_spotify_enabled.assert_called_once_with(False)

    def test_qr_only_in_lms_and_reset_on_leave(self):
        w = self.window
        self.assertTrue(w.lms_qr_button.isHidden())
        w.mode = 'lms'
        w.set_lms_view(True)
        self.assertFalse(w.lms_qr_button.isHidden())
        w.lms_qr_button.setChecked(True)
        self.assertFalse(w.lms_qr.isHidden())
        self.assertFalse(w.lms_qr.pixmap().isNull())
        self.assertTrue(w.lms_cover.isHidden())
        self.assertFalse(w.idle_timer.isActive())
        w.mode = 'radio'
        w.set_lms_view(False)
        self.assertTrue(w.lms_qr.isHidden())
        self.assertTrue(w.lms_qr_button.isHidden())
        self.assertTrue(w.lms_cover.isHidden())
        self.assertTrue(w.idle_timer.isActive())

    def test_spotify_hides_station_logos(self):
        w = self.window
        with patch.object(w, 'update_lms_status'):
            w.mode = 'lms'
            w.toggle_mode()
            self.assertEqual(w.mode, 'spotify')
            self.assertTrue(all(b.isHidden() for b in w.station_buttons))
            self.assertTrue(w.now_logo.isHidden())
            self.assertFalse(w.spotify_info.isHidden())
            w.toggle_mode()
        self.assertFalse(any(b.isHidden() for b in w.station_buttons))
        self.assertFalse(w.now_logo.isHidden())
        self.assertTrue(w.spotify_info.isHidden())

    @staticmethod
    def png():
        from PyQt5.QtCore import QBuffer
        from PyQt5.QtGui import QPixmap
        pixmap = QPixmap(64, 64)
        pixmap.fill()
        buffer = QBuffer()
        buffer.open(QBuffer.WriteOnly)
        pixmap.save(buffer, 'PNG')
        return bytes(buffer.data())

    @staticmethod
    def state(title, active=True):
        return '1 ' + json.dumps({
            'type': 'playback_state', 'is_active': active, 'item': {'decorations': {
                'identity': {'name': title},
                'visual_identity': {'cover': [{'size': 'large', 'url': f'https://img.test/{title}'}]},
                'creators': [{'entity': {'decorations': {'identity': {'name': 'Band'}}}}]}}})

    def test_spotify_cover_follows_playback(self):
        w = self.window
        with patch('spotify_status.threading.Thread'):
            w.mode = 'spotify'
            w.set_lms_view(False)
            status = w.spotify_status
            status.handle_line(self.state('Alt', active=False))
            self.assertFalse(w.spotify_info.isHidden())
            status.handle_line(self.state('Eins'))
            self.assertEqual(w.track_info.text(), 'Eins — Band')
            status.cover.emit('https://img.test/Eins', self.png())
            self.assertFalse(w.spotify_cover.isHidden())
            self.assertTrue(w.spotify_info.isHidden())
            status.handle_line(self.state('Zwei'))
            before = w.spotify_cover.pixmap().cacheKey()
            status.cover.emit('https://img.test/Eins', self.png())
            self.assertEqual(w.spotify_cover.pixmap().cacheKey(), before)
            status.handle_line('2 {"type":"playback_changed","status":"paused"}')
            self.assertFalse(w.spotify_cover.isHidden())
            status.handle_line('kein json {')
            status.handle_line('3 {"type":"device_changed","is_active":false}')
            self.assertTrue(w.spotify_cover.isHidden())
            self.assertFalse(w.spotify_info.isHidden())
            self.assertIn('Handy', w.track_info.text())

    def test_spotify_bad_cover_and_leaving(self):
        w = self.window
        with patch('spotify_status.threading.Thread'):
            w.mode = 'spotify'
            w.set_lms_view(False)
            w.spotify_status.handle_line(self.state('Eins'))
            w.spotify_status.cover.emit('https://img.test/Eins', b'')
            self.assertFalse(w.spotify_info.isHidden())
            self.assertEqual(w.track_info.text(), 'Eins — Band')
            w.mode = 'radio'
            w.set_lms_view(False)
            self.assertFalse(w.spotify_status.running)
            w.spotify_status.cover.emit('https://img.test/Eins', self.png())
            self.assertTrue(w.spotify_cover.isHidden())
            self.assertTrue(w.spotify_info.isHidden())


if __name__ == '__main__':
    unittest.main()
