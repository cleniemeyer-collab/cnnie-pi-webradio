"""Diashow auf HDMI, ohne den echten Bildausgang oder Immich anzufassen."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
from tests import test_tv_ui
from tests.test_spotify_qr import SpotifyQrTests
webradio = test_tv_ui.webradio


def webradio_http(server):
    from http.server import ThreadingHTTPServer
    return ThreadingHTTPServer(('127.0.0.1', 0), server._handler_class())


@unittest.skipIf(webradio is None, 'Qt/GStreamer unavailable')
class HdmiSlideshowTests(unittest.TestCase):
    setUpClass = test_tv_ui.TvUiTests.__dict__['setUpClass']

    def setUp(self):
        import hdmi_slideshow
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base = Path(folder.name)
        self.fb = base / 'fb'
        self.fb.write_bytes(b'\xff' * (320 * 240 * 4))
        for name, value in (('virtual_size', '320,240'), ('bits_per_pixel', '32'), ('stride', '1280')):
            (base / name).write_text(value + '\n')
        for name, value in (('FRAMEBUFFER', str(self.fb)), ('FRAMEBUFFER_INFO', base)):
            p = patch.object(hdmi_slideshow, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = patch.object(hdmi_slideshow.HdmiSlideshow, 'wake_output')
        self.wake = p.start()
        self.addCleanup(p.stop)
        p = patch.object(webradio, 'HDMI_ALBUMS_FILE', base / 'albums.json')
        p.start()
        self.addCleanup(p.stop)
        test_tv_ui.TvUiTests.setUp(self)
        self.show = self.window.hdmi_slideshow
        self.show.new_loader = MagicMock(side_effect=lambda: MagicMock())
        self.base = base

    def black(self):
        data = self.fb.read_bytes()
        return data[0::4].strip(b'\0') == data[1::4].strip(b'\0') == data[2::4].strip(b'\0') == b''

    def choose(self, value):
        def pick(dialog):
            dialog.choose(value)
        with patch.object(webradio.SlideshowDialog, 'exec_', pick):
            self.window.choose_slideshow()

    def test_photo_and_off_keep_music_and_size(self):
        w = self.window
        mode = w.mode
        with patch.object(w, 'start_slideshow') as local:
            self.choose('tv')
            local.assert_not_called()
        self.assertTrue(self.show.running)
        self.show.show_photo(self.show.loader, SpotifyQrTests.png(), {'date': '01.01.2026'})
        self.assertFalse(self.black())
        self.assertEqual(self.fb.stat().st_size, 320 * 240 * 4)
        self.assertEqual(w.mode, mode)
        self.assertIsNone(w.slideshow_loader)
        loader = self.show.loader
        self.choose('tv')
        self.assertFalse(self.show.running)
        loader.stop.assert_called_once()
        self.assertTrue(self.black())
        self.show.show_photo(loader, SpotifyQrTests.png(), {})
        self.assertTrue(self.black())

    def test_cancel_and_here(self):
        with patch.object(self.window, 'start_slideshow') as local:
            self.choose(None)
            local.assert_not_called()
            self.choose('here')
            local.assert_called_once()
        self.assertFalse(self.show.running)

    def test_tv_mode_ends_slideshow(self):
        self.show.start()
        self.window.toggle_tv()
        self.assertFalse(self.show.running)

    def test_unsupported_output_and_retry(self):
        (self.base / 'bits_per_pixel').write_text('16')
        self.choose('tv')
        self.assertFalse(self.show.running)
        self.assertIn('HDMI', self.window.track_info.text())
        (self.base / 'bits_per_pixel').write_text('32')
        self.show.start()
        self.show.loader_finished(self.show.loader)
        self.assertTrue(self.show.retry_timer.isActive())

    def test_caption_changes_only_when_needed(self):
        self.show.start()
        self.window.track_info.setText('Lied')
        with patch.object(self.show, 'write', return_value=True) as write:
            self.show.refresh_caption()
            self.show.refresh_caption()
            write.assert_called_once()

    def test_loader_merges_albums_and_falls_back(self):
        albums = [{'id': 'a', 'albumName': 'A'}, {'id': 'b', 'albumName': 'B'}, {'id': 'w', 'albumName': 'WEB Radio'}]
        photos = {'a': [{'id': '1'}, {'id': '2'}], 'b': [{'id': '2'}, {'id': '3'}], 'w': [{'id': '9'}]}
        for selection, expected in ((('a', 'b'), ['1', '2', '3']), ((), ['9']), (('weg',), ['9'])):
            loader = webradio.ImmichSlideshowLoader(self.base, album_ids=selection)
            with patch.object(loader, 'request_json', return_value=albums), \
                    patch.object(loader, 'load_album_assets', side_effect=lambda _u, _k, album: photos[album]):
                self.assertEqual([x['id'] for x in loader.load_assets('', '')], expected)

    def test_chronological_order(self):
        config = self.base / 'immich.json'
        config.write_text('{"immich_url": "http://x", "api_key": "k"}')
        photos = [{'id': 'ohne'}, {'id': '2', 'localDateTime': '2024-05-02T09:00:00.000Z'},
                  {'id': '3', 'localDateTime': None, 'fileCreatedAt': '2024-05-03T00:00:00.000Z'},
                  {'id': '1', 'localDateTime': '2024-05-01T23:00:00.000Z'}]
        for chronological in (True, False):
            loader = webradio.ImmichSlideshowLoader(config, chronological=chronological)
            loader.stop_event = MagicMock()
            loader.stop_event.is_set.return_value = False
            loader.stop_event.wait.side_effect = [False] * 3 + [True]
            with patch.object(loader, 'load_assets', return_value=list(photos)), \
                    patch.object(webradio.random, 'shuffle') as shuffle, \
                    patch.object(loader, 'load_slide', return_value=None) as load:
                loader.run()
            self.assertEqual(shuffle.called, not chronological)
            self.assertEqual([c.args[2]['id'] for c in load.call_args_list],
                             ['1', '2', '3', 'ohne'] if chronological else ['ohne', '2', '3', '1'])

    def test_loader_waits_when_offline(self):
        config = self.base / 'immich.json'
        config.write_text('{"immich_url": "http://x", "api_key": "k"}')
        loader = webradio.ImmichSlideshowLoader(config)
        loader.stop_event = MagicMock()
        loader.stop_event.is_set.return_value = False
        loader.stop_event.wait.side_effect = [False, True]
        with patch.object(loader, 'load_assets', return_value=[{'id': 'a'}, {'id': 'b'}]), \
                patch.object(loader, 'load_slide', return_value=None) as load:
            loader.run()
        self.assertEqual(load.call_count, 2)
        loader.stop_event.wait.assert_called_with(5)

    def test_web_switch(self):
        import json
        import threading
        import time
        import urllib.error
        import urllib.request
        from web_admin import RadioAdminServer
        w = self.window
        server = RadioAdminServer(MagicMock(), self.base, self.base, lambda: None,
                                  host='127.0.0.1', port=0, slideshow=webradio.HdmiSlideshowSwitch(w))
        httpd = webradio_http(server)
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        base = f'http://127.0.0.1:{httpd.server_address[1]}'

        def get(path):
            return urllib.request.urlopen(base + path, timeout=5).read().decode()

        def post(value, path='/api/slideshow', name='on'):
            urllib.request.urlopen(base + path, data=f'{name}={value}'.encode(), timeout=5).read()
            for _ in range(20):
                self.app.processEvents()
                time.sleep(0.01)

        self.assertIn('Diashow auf dem Fernseher', get('/tv'))
        post(1)
        self.assertTrue(self.show.running)
        self.assertTrue(json.loads(get('/api/slideshow'))['running'])
        post(1)
        self.assertTrue(self.show.running)
        self.wake.assert_called_once()
        loader = self.show.loader
        post('1', '/api/slideshow/step', 'direction')
        loader.navigate.assert_called_once_with(1)
        a, b = 'a' * 36, 'b' * 36
        post(f'{a}&album={b}', '/api/slideshow/albums', 'album')
        loader.stop.assert_called_once()
        self.assertIsNot(self.show.loader, loader)
        self.assertEqual(w.hdmi_albums, [a, b])
        self.assertEqual(w.load_hdmi_albums(), ([a, b], False))
        post(f'{a}&album={b}&order=time', '/api/slideshow/albums', 'album')
        self.assertTrue(w.hdmi_chronological)
        self.assertEqual(w.load_hdmi_albums(), ([a, b], True))
        for value, path, name in (('', '/api/slideshow/albums', 'album'),
                                  ('../x', '/api/slideshow/albums', 'album'),
                                  (f'{a}&order=x', '/api/slideshow/albums', 'album'),
                                  ('5', '/api/slideshow/step', 'direction')):
            with self.assertRaises(urllib.error.HTTPError):
                post(value, path, name)
        (self.base / 'immich_config.json').write_text('{"immich_url": "http://x", "api_key": "geheim"}')
        documents = [{'id': a, 'albumName': 'Zoo', 'assetCount': 3}, {'id': b, 'albumName': 'Leer', 'assetCount': 0},
                     {'id': 'c' * 36, 'albumName': 'WEB Radio', 'assetCount': 2}]
        real = urllib.request.urlopen

        def fake(target, *args, **kwargs):
            if isinstance(target, str):
                return real(target, *args, **kwargs)
            answer = MagicMock()
            answer.__enter__.return_value.read.return_value = json.dumps(documents)
            return answer
        with patch('web_admin.urllib.request.urlopen', fake):
            text = get('/api/slideshow/albums')
            self.assertNotIn('geheim', text)
            self.assertTrue(json.loads(text)['chronological'])
            self.assertEqual([(x['name'], x['selected']) for x in json.loads(text)['albums']],
                             [('Zoo', True), ('WEB Radio', False)])
            w.hdmi_albums = []
            self.assertEqual([x['name'] for x in json.loads(get('/api/slideshow/albums'))['albums']
                              if x['selected']], ['WEB Radio'])
        post(0)
        self.assertFalse(self.show.running)
        with self.assertRaises(urllib.error.HTTPError):
            post('x')
        w.mode = 'tv'
        post(1)
        self.assertFalse(self.show.running)
        self.assertFalse(json.loads(get('/api/slideshow'))['available'])
        w.mode = 'radio'
        server.slideshow = None
        with self.assertRaises(urllib.error.HTTPError):
            get('/tv')


if __name__ == '__main__':
    unittest.main()
