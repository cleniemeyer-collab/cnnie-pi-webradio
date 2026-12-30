"""Passwortschutz der Verwaltung. Über 127.0.0.2 gilt der Test als fremdes Gerät."""
import http.client
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.parse import urlencode
import admin_password
from web_admin import RadioAdminServer


class AdminPasswordTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        switch = MagicMock()
        switch.state.return_value = {'running': False, 'available': True}
        self.switch = switch
        store = MagicMock()
        store.list_stations.return_value = []
        self.server = RadioAdminServer(store, self.base, self.base, lambda: None, slideshow=switch)
        self.httpd = ThreadingHTTPServer(('0.0.0.0', 0), self.server._handler_class())
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def ask(self, method, path, form=None, cookie='', source='127.0.0.2', host='192.168.42.123'):
        c = http.client.HTTPConnection('127.0.0.1', self.httpd.server_address[1], timeout=10,
                                       source_address=(source, 0))
        c.request(method, path, urlencode(form) if form else None, {'Host': host, 'Cookie': cookie})
        r = c.getresponse()
        body = r.read().decode()
        c.close()
        return r, body

    def login(self, password, to='/'):
        return self.ask('POST', '/login', {'password': password, 'to': to})

    def test_everything_but_the_switch_is_locked(self):
        for is_set in (False, True):
            if is_set:
                self.server.password.set('richtig-lang')
            for path in ('/', '//', '/?x=1'):
                self.assertEqual(self.ask('GET', path)[0].getheader('Location'), '/login')
            for path in ('/api/stations', '/api/search?q=x', '/api/login-status', '/api/web-auth',
                         '/api/web-auth/albums', '/api/slideshow/albums', '/assets/x.png', '/x'):
                self.assertEqual(self.ask('GET', path)[0].status, 401, path)
            for path in ('/api/add', '/api/add-manual', '/api/startup', '/api/delete', '/api/move',
                         '/api/web-auth/toggle', '/api/web-auth/password', '/api/web-auth/users/add',
                         '/api/web-auth/users/delete', '/api/slideshow/albums'):
                self.assertEqual(self.ask('POST', path, {'a': 'b'})[0].status, 401, path)
        self.switch.select_albums.assert_not_called()

    def test_guest_switch_stays_open(self):
        self.assertEqual(self.ask('GET', '/tv')[0].status, 200)
        self.assertEqual(self.ask('GET', '/api/slideshow')[0].status, 200)
        self.assertEqual(self.ask('POST', '/api/slideshow', {'on': '1'})[0].status, 200)
        self.assertEqual(self.ask('POST', '/api/slideshow/step', {'direction': '1'})[0].status, 200)
        self.switch.switch.assert_called_once_with(True)

    def test_login_and_change_logs_out(self):
        self.assertIn('noch kein Passwort', self.login('')[1])
        self.server.password.set('richtig-lang')
        r, body = self.login('falsch-falsch')
        self.assertIn('stimmt nicht', body)
        self.assertIsNone(r.getheader('Set-Cookie'))
        r, _ = self.login('richtig-lang', 'http://boese.test')
        self.assertEqual(r.getheader('Location'), '/')
        r, _ = self.login('richtig-lang', '/tv')
        self.assertEqual(r.getheader('Location'), '/tv')
        header = r.getheader('Set-Cookie')
        self.assertIn('HttpOnly', header)
        cookie = header.split(';')[0]
        self.assertEqual(self.ask('GET', '/', cookie=cookie)[0].status, 200)
        self.assertEqual(self.ask('GET', '/api/stations', cookie=cookie)[0].status, 200)
        self.assertEqual(self.ask('GET', '/api/stations', cookie=cookie + '0')[0].status, 401)
        with patch.object(admin_password.time, 'time', return_value=9e9):
            self.assertEqual(self.ask('GET', '/api/stations', cookie=cookie)[0].status, 401)
        self.server.password.set('anderes-lang')
        self.assertEqual(self.ask('GET', '/api/stations', cookie=cookie)[0].status, 401)

    def test_pi_itself_needs_no_password(self):
        self.assertEqual(self.ask('GET', '/', source='127.0.0.1', host='127.0.0.1:8088')[0].status, 200)
        self.assertEqual(self.ask('GET', '/', source='127.0.0.1', host='boese.test')[0].status, 303)

    def test_file_private_and_short_password_refused(self):
        with self.assertRaises(ValueError):
            self.server.password.set('kurz')
        self.assertFalse(self.server.password.is_set())
        self.server.password.set('richtig-lang')
        self.assertEqual(self.server.password.path.stat().st_mode & 0o777, 0o600)
        self.assertNotIn('richtig', self.server.password.path.read_text())

    def test_too_many_attempts(self):
        self.server.password.set('richtig-lang')
        with patch.object(self.server.password, 'check', return_value=False):
            for _ in range(11):
                self.login('x')
        self.assertIn('Zu viele', self.login('richtig-lang')[1])


if __name__ == '__main__':
    unittest.main()
