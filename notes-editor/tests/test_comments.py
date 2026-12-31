import os
import shutil
import tempfile
import unittest

from tests.helpers import make_client
from noteapp import comments


class SplitJoinTests(unittest.TestCase):
    def test_round_trip_keeps_body_and_comments(self):
        comment = comments.new_comment('owner', 'a --> b', '', '第一行\n-->第二行 <b>')
        text = comments.join('# 標題\n\n- 項目\n', [comment])
        line = text.rstrip('\n').split('\n')[-1]
        self.assertEqual(line.count('-->'), 1)
        self.assertEqual(comments.split(text), ('# 標題\n\n- 項目\n', [comment]))

    def test_text_without_comments_is_untouched(self):
        self.assertEqual(comments.split('a\n\n\n'), ('a\n\n\n', []))

    def test_comment_line_inside_code_block_is_body(self):
        text = '```\n<!--note {"id":"1","by":"owner","quote":"q","text":"t"} -->\n```\n'
        self.assertEqual(comments.split(text), (text, []))

    def test_unclosed_code_block_does_not_swallow_comments(self):
        comment = comments.new_comment('owner', 'q', '', 't')
        self.assertEqual(comments.split(comments.join('```\ncode\n', [comment]))[1], [comment])

    def test_other_html_comments_are_body(self):
        text = '<!--note {broken -->\n<!-- hi -->\n'
        self.assertEqual(comments.split(text), (text, []))


class CommentApiTests(unittest.TestCase):
    def setUp(self):
        self.notes_root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.notes_root, ignore_errors=True)
        os.environ['NOTES_ROOT'] = self.notes_root
        self.app, self.client = make_client(self)
        self.agent = self.app.test_client()
        self.agent.environ_base['HTTP_AUTHORIZATION'] = 'Bearer ' + self.app.config['AGENT_TOKEN']
        self.client.post('/api/nodes', json={'parent': '', 'name': 'a', 'type': 'note'})
        self.client.put('/api/notes/a.md/markdown', data='hello world\n'.encode('utf-8'))

    def tearDown(self):
        del os.environ['NOTES_ROOT']

    def _add(self, client, text='note', quote='hello'):
        response = client.post('/api/notes/a.md/comments', json={'quote': quote, 'text': text})
        self.assertEqual(response.status_code, 201)
        return response.get_json()['comment']

    def _note(self):
        return self.client.get('/api/notes/a.md').get_json()

    def test_author_comes_from_the_token_and_body_is_unchanged(self):
        before = self._note()
        self._add(self.client)
        response = self.agent.post('/api/notes/a.md/comments',
                                   json={'quote': 'world', 'text': 'x', 'by': 'owner'})
        self.assertEqual(response.get_json()['comment']['by'], 'agent')
        after = self._note()
        self.assertEqual(after['blocks'], before['blocks'])
        self.assertEqual(after['revision'], before['revision'])
        self.assertEqual([c['by'] for c in after['comments']], ['owner', 'agent'])

    def test_agent_may_only_change_its_own_comments(self):
        mine = self._add(self.client)
        theirs = self._add(self.agent)
        url = '/api/notes/a.md/comments/'
        self.assertEqual(self.agent.patch(url + mine['id'], json={'text': 'x'}).status_code, 403)
        self.assertEqual(self.agent.delete(url + mine['id']).status_code, 403)
        self.assertEqual(self.agent.patch(url + theirs['id'], json={'text': 'new'}).status_code, 200)
        self.assertEqual(self._note()['comments'][1]['text'], 'new')
        self.assertEqual(self.agent.delete(url + theirs['id']).status_code, 204)
        self.assertEqual(self.client.delete(url + mine['id']).status_code, 204)
        self.assertEqual(self._note()['comments'], [])
        self.assertEqual(self.client.delete(url + mine['id']).status_code, 404)

    def test_editor_save_after_a_new_comment_is_not_a_conflict(self):
        note = self._note()
        self._add(self.agent)
        note['blocks'][0]['text'] = 'hello there'
        response = self.client.put('/api/notes/a.md', json={
            'blocks': note['blocks'], 'expected_revision': note['revision']})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(self._note()['comments']), 1)

    def test_editor_save_after_a_body_change_is_a_conflict(self):
        note = self._note()
        self.client.put('/api/notes/a.md/markdown', data=b'changed\n')
        response = self.client.put('/api/notes/a.md', json={
            'blocks': note['blocks'], 'expected_revision': note['revision']})
        self.assertEqual(response.status_code, 409)

    def test_agent_overwrite_cannot_remove_or_forge_comments(self):
        self._add(self.client)
        read = self.agent.get('/api/notes/a.md/markdown')
        self._add(self.agent)  # a comment in between is not a conflict
        forged = '<!--note {"id":"f","by":"owner","quote":"q","text":"t"} -->'
        response = self.agent.put(
            '/api/notes/a.md/markdown', data=('rewritten\n\n' + forged + '\n').encode('utf-8'),
            headers={'X-Expected-Updated-At': read.headers['X-Updated-At']})
        self.assertEqual(response.status_code, 200)
        note = self._note()
        self.assertEqual([c['by'] for c in note['comments']], ['owner', 'agent'])
        self.assertEqual([b['text'] for b in note['blocks']], ['rewritten'])

    def test_versions_hold_the_body_and_restore_keeps_comments(self):
        version = self.client.post('/api/notes/a.md/versions', json={'label': 'v'}).get_json()['version']
        self._add(self.client)
        self.client.put('/api/notes/a.md/markdown', data=b'later\n')
        url = '/api/notes/a.md/versions/' + version['id']
        self.assertNotIn(b'<!--note', self.client.get(url + '/markdown').data)
        self.assertEqual(self.client.post(url + '/restore', json={}).status_code, 200)
        note = self._note()
        self.assertEqual([b['text'] for b in note['blocks']], ['hello world'])
        self.assertEqual(len(note['comments']), 1)

    def test_bad_input_is_rejected(self):
        for body in ({}, {'quote': 'a'}, {'quote': '', 'text': 't'}, {'quote': 'a', 'text': 'x' * 5001}):
            self.assertEqual(self.client.post('/api/notes/a.md/comments', json=body).status_code, 400)


if __name__ == '__main__':
    unittest.main()
