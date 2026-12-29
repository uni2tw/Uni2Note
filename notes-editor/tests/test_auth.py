import os
import shutil
import tempfile
import time
import unittest
from unittest import mock

from tests.helpers import make_client


class AuthTests(unittest.TestCase):
    def setUp(self):
        self.notes_root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.notes_root, ignore_errors=True)
        os.environ['NOTES_ROOT'] = self.notes_root
        self.app, self.owner = make_client(self)
        self.token = self.app.config['OWNER_TOKEN']
        self.agent = self.app.test_client()
        self.agent.environ_base['HTTP_AUTHORIZATION'] = 'Bearer ' + self.app.config['AGENT_TOKEN']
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
        self.app.config['OWNER_TOKEN'] = 'another-token'
        self.assertEqual(self.browser.get('/api/tree').status_code, 401)

    def test_token_file_is_reused_on_restart(self):
        from noteapp import create_app
        self.assertEqual(create_app().config['OWNER_TOKEN'], self.token)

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
        self.assertEqual(self.owner.put(url, data=b'\xff\xfe').status_code, 400)
        self.assertEqual(self.agent.get('/api/notes/missing.md/markdown').status_code, 404)

    def _agent_write(self, text):
        url = '/api/notes/a.md/markdown'
        stamp = self.agent.get(url).headers['X-Updated-At']
        response = self.agent.put(url, data=text.encode('utf-8'), headers={'X-Expected-Updated-At': stamp})
        self.assertEqual(response.status_code, 200)

    def _agent_versions(self):
        url = '/api/notes/a.md/versions'
        listed = self.agent.get(url).get_json()['versions']
        return [self.agent.get('%s/%s/markdown' % (url, v['id'])).get_data(as_text=True)
                for v in listed if v['kind'] == 'agent']

    def test_agent_token_cannot_log_in(self):
        response = self.browser.post('/api/auth/login', json={'token': self.app.config['AGENT_TOKEN']})
        self.assertEqual(response.status_code, 401)

    def test_agent_is_limited_to_the_allowed_requests(self):
        self.assertEqual(self._create(self.agent).status_code, 201)
        self.assertEqual(self.agent.get('/api/tree').status_code, 200)
        self.assertEqual(self.agent.post('/api/notes/a.md/versions', json={'label': 'x'}).status_code, 201)
        version = self.agent.get('/api/notes/a.md/versions').get_json()['versions'][0]['id']
        refused = [
            self.agent.delete('/api/nodes/a.md'),
            self.agent.patch('/api/nodes/a.md', json={'target': 'b.md'}),
            self.agent.get('/api/notes/a.md'),
            self.agent.put('/api/notes/a.md', json={'blocks': []}),
            self.agent.post('/api/notes/a.md/images'),
            self.agent.get('/api/files/a.md'),
            self.agent.delete('/api/notes/a.md/versions/' + version),
            self.agent.post('/api/notes/a.md/versions/%s/restore' % version),
            self.agent.get('/api/no-such-route'),
        ]
        self.assertEqual([r.status_code for r in refused], [403] * len(refused))
        self.assertEqual(self.owner.delete('/api/nodes/a.md').status_code, 204)

    def test_agent_overwrite_requires_the_timestamp(self):
        self._create(self.owner)
        response = self.agent.put('/api/notes/a.md/markdown', data=b'x')
        self.assertEqual(response.status_code, 428)

    def test_burst_of_agent_writes_keeps_only_the_original(self):
        self._create(self.owner)
        self.owner.put('/api/notes/a.md/markdown', data=b'original')
        for i in range(5):
            self._agent_write('agent %d' % i)
        self.assertEqual(self._agent_versions(), ['original'])

    def test_owner_edit_in_between_is_preserved(self):
        self._create(self.owner)
        self.owner.put('/api/notes/a.md/markdown', data=b'original')
        self._agent_write('agent 1')
        self.owner.put('/api/notes/a.md/markdown', data=b'owner edit')
        self._agent_write('agent 2')
        self.assertEqual(self._agent_versions(), ['owner edit', 'original'])

    def test_agent_write_after_an_hour_starts_a_new_version(self):
        self._create(self.owner)
        self.owner.put('/api/notes/a.md/markdown', data=b'original')
        self._agent_write('agent 1')
        later = time.time() + 3601
        with mock.patch('noteapp.versions.time.time', return_value=later):
            self._agent_write('agent 2')
        self.assertEqual(self._agent_versions(), ['agent 1', 'original'])

    def test_owner_writes_make_no_versions(self):
        self._create(self.owner)
        self.owner.put('/api/notes/a.md/markdown', data=b'one')
        self.owner.put('/api/notes/a.md/markdown', data=b'two')
        self.assertEqual(self.owner.get('/api/notes/a.md/versions').get_json()['versions'], [])


if __name__ == '__main__':
    unittest.main()
