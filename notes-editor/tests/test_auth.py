import os
import shutil
import tempfile
import unittest

from tests.helpers import make_client


class AuthTests(unittest.TestCase):
    def setUp(self):
        self.notes_root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.notes_root, ignore_errors=True)
        os.environ['NOTES_ROOT'] = self.notes_root
        self.app, self.agent = make_client(self)
        self.token = self.app.config['AGENT_TOKEN']
        self.browser = self.app.test_client()

    def tearDown(self):
        del os.environ['NOTES_ROOT']

    def _login(self):
        return self.browser.post('/api/auth/login', json={'token': self.token})

    def _create(self, client, **headers):
        return client.post('/api/nodes', json={'parent': '', 'name': 'a', 'type': 'note'}, headers=headers)

    def test_localhost_without_token_is_rejected(self):
        self.assertEqual(self.browser.get('/api/tree').status_code, 401)
        self.assertEqual(self.browser.get('/api/files/x.png').status_code, 401)
        self.assertEqual(self.browser.get('/').status_code, 200)

    def test_bearer_token(self):
        self.assertEqual(self.agent.get('/api/tree').status_code, 200)
        self.assertEqual(self._create(self.agent).status_code, 201)
        bad = self.browser.get('/api/tree', headers={'Authorization': 'Bearer nope'})
        self.assertEqual(bad.status_code, 401)

    def test_login_sets_httponly_cookie(self):
        response = self._login()
        self.assertEqual(response.status_code, 200)
        cookie = response.headers['Set-Cookie']
        self.assertIn('HttpOnly', cookie)
        self.assertIn('SameSite=Strict', cookie)
        self.assertNotIn(self.token, cookie)
        self.assertEqual(self.browser.get('/api/tree').status_code, 200)

    def test_cookie_writes_need_csrf_header(self):
        self._login()
        self.assertEqual(self._create(self.browser).status_code, 403)
        self.assertEqual(self._create(self.browser, **{'X-Requested-With': 'uni2note'}).status_code, 201)

    def test_forged_and_expired_cookies_are_rejected(self):
        for value in ('9999999999.deadbeef', '1.' + 'a' * 64, 'garbage'):
            self.browser.set_cookie('localhost', 'uni2note_session', value)
            self.assertEqual(self.browser.get('/api/tree').status_code, 401, value)

    def test_rotating_the_token_invalidates_cookies(self):
        self._login()
        self.app.config['AGENT_TOKEN'] = 'another-token'
        self.assertEqual(self.browser.get('/api/tree').status_code, 401)

    def test_token_file_is_reused_on_restart(self):
        from noteapp import create_app
        self.assertEqual(create_app().config['AGENT_TOKEN'], self.token)

    def test_repeated_failures_are_rate_limited(self):
        for _ in range(10):
            self.assertEqual(self.browser.post('/api/auth/login', json={'token': 'x'}).status_code, 401)
        self.assertEqual(self._login().status_code, 429)

    def test_markdown_round_trip_and_conflict(self):
        self._create(self.agent)
        url = '/api/notes/a.md/markdown'
        stamp = self.agent.get(url).headers['X-Updated-At']
        put = self.agent.put(url, data='# 標題\r\n\r\n- 項目\r\n'.encode('utf-8'),
                             headers={'X-Expected-Updated-At': stamp})
        self.assertEqual(put.status_code, 200)
        self.assertEqual(self.agent.get(url).get_data(as_text=True), '# 標題\n\n- 項目\n')
        stale = self.agent.put(url, data=b'x', headers={'X-Expected-Updated-At': '1.0'})
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(self.agent.put(url, data=b'\xff\xfe').status_code, 400)
        self.assertEqual(self.agent.get('/api/notes/missing.md/markdown').status_code, 404)


if __name__ == '__main__':
    unittest.main()
