"""Quelle Spotify und QR-Knopf, ohne Dienste oder Ton anzufassen."""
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


if __name__ == '__main__':
    unittest.main()
