import unittest
from unittest.mock import patch
try:
    from PyQt5.QtCore import QCoreApplication, QProcess
    from tv_player import TvPlayer, USB_SINK
except ImportError:
    TvPlayer = None


@unittest.skipIf(TvPlayer is None, 'Qt unavailable')
class TvPlayerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # QApplication is also needed by the UI tests in the same process.
        import os
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PyQt5.QtWidgets import QApplication
        cls.app = QCoreApplication.instance() or QApplication([])

    def setUp(self):
        self.player = TvPlayer()
        self.addCleanup(self.player.kill_timer.stop)
        self.addCleanup(self.player.black_timer.stop)
        for obj, name in [(self.player.process, 'start'), (self.player.process, 'terminate'),
                          (self.player.black, 'start')]:
            p = patch.object(obj, name)
            p.start()
            self.addCleanup(p.stop)
        p = patch('tv_player.shutil.which', return_value='/usr/bin/cvlc')
        p.start()
        self.addCleanup(p.stop)
        p = patch('tv_player.Path.read_text', return_value='1280,720')
        p.start()
        self.addCleanup(p.stop)

    def test_explicit_output_and_satip(self):
        self.player.play('rtsp://host/tv')
        program, args = self.player.process.start.call_args.args
        self.assertEqual(program, 'cvlc')
        self.assertEqual(args[-1], 'satip://host/tv')
        self.assertEqual(self.player.process.processEnvironment().value('PULSE_SINK'), USB_SINK)

    def test_vlc_does_not_inherit_gui_display(self):
        import os
        with patch.dict(os.environ, {'DISPLAY': ':0', 'WAYLAND_DISPLAY': 'wayland-0'}):
            player = TvPlayer()
            env = player.process.processEnvironment()
            self.assertFalse(env.contains('DISPLAY'))
            self.assertFalse(env.contains('WAYLAND_DISPLAY'))
            self.assertEqual(os.environ['DISPLAY'], ':0')
            self.assertEqual(env.value('PULSE_SINK'), USB_SINK)

    def test_unity_gain(self):
        self.player.play('rtsp://host/tv')
        self.assertIn('--gain=1.0', self.player.process.start.call_args.args[1])

    def test_rapid_switch_only_starts_latest_after_black(self):
        p = self.player
        with patch.object(p.process, 'state', return_value=QProcess.Running):
            p.play('rtsp://host/one')
            p.play('rtsp://host/two')
        self.assertTrue(p.kill_timer.isActive())
        p.process.start.assert_not_called()
        p.finished(0, QProcess.NormalExit)
        p.black.start.assert_called_once()
        p.process.start.assert_not_called()
        p.black_finished(0, QProcess.NormalExit)
        self.assertEqual(p.process.start.call_args.args[1][-1], 'satip://host/two')
        self.assertFalse(p.kill_timer.isActive())

    def test_software_profile_survives_pending_switch(self):
        p = self.player
        with patch.object(p.process, 'state', return_value=QProcess.Running):
            p.play('rtsp://host/rtl', software_blend=True)
        p.finished(0, QProcess.NormalExit)
        p.black_finished(0, QProcess.NormalExit)
        args = p.process.start.call_args.args[1]
        self.assertIn('--avcodec-codec=h264', args)
        self.assertIn('--deinterlace-mode=blend', args)
        self.assertNotIn('--deinterlace=0', args)
        p.play('rtsp://host/hd')
        args = p.process.start.call_args.args[1]
        self.assertIn('--deinterlace=0', args)
        self.assertNotIn('--avcodec-codec=h264', args)

    def test_stop_cancels_pending_switch(self):
        p = self.player
        with patch.object(p.process, 'state', return_value=QProcess.Running):
            p.play('rtsp://host/two')
            p.stop()
        p.finished(0, QProcess.NormalExit)
        p.black_finished(0, QProcess.NormalExit)
        p.process.start.assert_not_called()

    def test_missing_vlc_reports_error(self):
        errors = []
        self.player.status.connect(errors.append)
        with patch('tv_player.shutil.which', return_value=None):
            self.player.play('rtsp://host/tv')
        self.player.process.start.assert_not_called()
        self.assertIn('VLC', errors[0])
