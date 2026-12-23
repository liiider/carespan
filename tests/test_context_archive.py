import unittest
from unittest.mock import patch

import model
from catalog import read
from context_replay import STUDY, session
from context_score import check, results


class LocalInputArchive(unittest.TestCase):
    def test_saved_requests_rebuild_from_snapshot_and_local_history(self):
        saved = read(STUDY / 'checks/verified/run.json')
        questions = read(STUDY / 'questions.json')
        count = 0

        def choose(*_):
            return saved[count]['plan']

        def respond(messages, emit, cfg):
            item = saved[count]
            self.assertEqual(messages, item['request']['messages'], item['ref'])
            emit(item['generated'])
            return item['generated'], {'model': cfg['model'], 'end': 'stop'}

        def verify(item):
            nonlocal count
            old = saved[count]
            for field in ('ref', 'actor', 'question', 'request', 'selection_request', 'answer'):
                self.assertEqual(item.get(field), old.get(field), (field, old['ref']))
            for field in ('sources', 'locations'):
                self.assertEqual(item['result'].get(field), old['result'].get(field))
            for key in ('name', 'args', 'result'):
                self.assertEqual([x[key] for x in item['result'].get('tools', [])],
                                 [x[key] for x in old['result'].get('tools', [])])
            count += 1

        cfg = {k: saved[0]['request'][k] for k in ('model', 'temperature', 'max_tokens')}
        with patch.object(model, 'configuration', return_value=cfg), patch.object(model, 'complete', respond), \
                patch.object(model, 'select_tools', choose), patch.object(model, 'connection', side_effect=AssertionError):
            for _ in results('verified')['Q1']:
                session(questions, verify)
        self.assertEqual(count, len(saved))

    def test_browser_answers_and_tool_counts_match_current_conditions(self):
        run = read(STUDY / 'final-paired/results.json')
        self.assertEqual(run['problems'], [])
        self.assertEqual({r['id'] for r in run['records']}, set(read(STUDY / 'questions.json')))
        for item in run['records']:
            self.assertEqual(item['id'].startswith('D'), bool(item['cardNames']))
            self.assertTrue(all(check(item['id'], item['answer']).values()), item['id'])
