import json
import os
import re
import shutil
import tempfile
import unittest

from tests.helpers import make_client
from noteapp.auth import AGENT_ALLOWED

SPEC_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'openapi.json')


class OpenApiTests(unittest.TestCase):
    def setUp(self):
        self.notes_root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.notes_root, ignore_errors=True)
        os.environ['NOTES_ROOT'] = self.notes_root
        self.app, self.client = make_client(self)
        with open(SPEC_PATH, encoding='utf-8') as f:
            self.spec = json.load(f)

    def tearDown(self):
        del os.environ['NOTES_ROOT']

    def test_spec_lists_exactly_what_the_agent_may_call(self):
        samples = {'path': 'a.md', 'version_id': '20260101-000000',
                   'comment_id': 'a1b2c3'}
        adapter = self.app.url_map.bind('localhost')
        documented = set()
        for path, item in self.spec['paths'].items():
            url = re.sub(r'\{(\w+)\}', lambda m: samples[m.group(1)], path)
            for method in set(item) & {'get', 'put', 'post', 'patch', 'delete'}:
                endpoint, _ = adapter.match(url, method=method.upper())
                documented.add((method.upper(), endpoint))
        self.assertEqual(documented, set(AGENT_ALLOWED))

    def test_encoded_slash_in_note_path_is_accepted(self):
        self.client.post('/api/nodes', json={'parent': '', 'name': 'dir', 'type': 'folder'})
        self.client.post('/api/nodes', json={'parent': 'dir', 'name': 'a', 'type': 'note'})
        self.assertEqual(self.client.get('/api/notes/dir%2Fa.md/markdown').status_code, 200)

    def test_spec_is_served_without_a_token(self):
        response = self.app.test_client().get('/openapi.json')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(response.data.decode('utf-8')), self.spec)
        response.close()


if __name__ == '__main__':
    unittest.main()
