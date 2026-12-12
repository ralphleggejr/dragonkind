import json
import os
import unittest
from unittest.mock import patch

from dragonbot.guide_advisor import (API_HOST, API_PATH, DEFAULT_MODEL, MAX_RESPONSE_BYTES,
                                     REQUEST_TIMEOUT_SECONDS, advise_guide_menu)


STAGE = 'injured_cadet'
GUIDE = ('Use their belt as tourniquet', 'Leave them to die', 'Take their weapons')
VISIBLE = ('Take the cadet’s weapons', 'Use the cadet’s belt to staunch the blood flow', 'Keep going without helping')


def response_body(text, status='completed', kind='output_text'):
    return json.dumps({'status': status, 'output': [
        {'type': 'message', 'role': 'assistant', 'content': [{'type': kind, 'text': text}]},
    ]}).encode()


class GuideAdvisorTests(unittest.TestCase):
    def setUp(self):
        environment = patch.dict(os.environ, {'OPENAI_API_KEY': 'fixture-key', 'DRAGONBOT_OPENAI_MODEL': ''}, clear=True)
        connection = patch('dragonbot.guide_advisor.http.client.HTTPSConnection')
        self.addCleanup(environment.stop)
        self.addCleanup(connection.stop)
        environment.start()
        self.connect = connection.start()
        self.client = self.connect.return_value
        self.response = self.client.getresponse.return_value.__enter__.return_value
        self.response.status = 200
        self.response.read.return_value = response_body('{"indices": [1, 2, 0]}')

    def test_requests_a_private_structured_mapping_and_returns_zero_based_indices(self):
        self.assertEqual(advise_guide_menu(STAGE, GUIDE, VISIBLE), (1, 2, 0))

        self.connect.assert_called_once_with(API_HOST, timeout=REQUEST_TIMEOUT_SECONDS)
        request = self.client.request.call_args
        self.assertEqual(request.args, ('POST', API_PATH))
        self.assertEqual(request.kwargs['headers']['Authorization'], 'Bearer fixture-key')
        payload = json.loads(request.kwargs['body'])
        self.assertEqual(payload['model'], DEFAULT_MODEL)
        self.assertIs(payload['store'], False)
        self.assertTrue(payload['text']['format']['strict'])
        self.assertEqual(json.loads(payload['input']), {
            'stage': STAGE, 'guide_choices': list(GUIDE), 'visible_labels': list(VISIBLE),
        })
        self.assertNotIn('fixture-key', json.dumps(payload))
        self.response.read.assert_called_once_with(MAX_RESPONSE_BYTES + 1)
        self.client.close.assert_called_once()

    def test_is_opt_in_and_uses_an_optional_model_override(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(advise_guide_menu(STAGE, GUIDE, VISIBLE))
        self.connect.assert_not_called()

        with patch.dict(os.environ, {'DRAGONBOT_OPENAI_MODEL': 'fixture-model'}):
            self.assertEqual(advise_guide_menu(STAGE, GUIDE, VISIBLE), (1, 2, 0))
        self.assertEqual(json.loads(self.client.request.call_args.kwargs['body'])['model'], 'fixture-model')

    def test_skips_incomplete_duplicate_and_unsuitable_menus(self):
        for stage, guide, visible in (
            (STAGE, GUIDE, VISIBLE[:2]),
            (STAGE, GUIDE, ('same', 'same', 'third')),
            (STAGE, ('same', 'same', 'third'), VISIBLE),
            (STAGE, GUIDE, ('safe', ' ' * 1201, 'third')),
            ('stage and an account identifier', GUIDE, VISIBLE),
        ):
            with self.subTest(stage=stage, guide=guide):
                self.assertIsNone(advise_guide_menu(stage, guide, visible))
        self.connect.assert_not_called()

    def test_rejects_non_permutations_and_any_extra_output(self):
        for invalid in (
            '{"indices": [0, 0, 2]}', '{"indices": [0, 1, 3]}', '{"indices": [-1, 1, 2]}',
            '{"indices": [true, 0, 2]}', '{"indices": ["1", 0, 2]}', '{"indices": [1.0, 0, 2]}',
            '{"indices": [2, 0]}', '{"indices": [1, 2, 0, 3]}', '{"indices": null}',
            '{"indices": [1, 2, 0], "extra": false}', '{"indices": [0, 1, 2], "indices": [1, 2, 0]}',
            '[1, 2, 0]', '```json\n{"indices": [1, 2, 0]}\n```',
        ):
            with self.subTest(invalid=invalid):
                self.response.read.return_value = response_body(invalid)
                self.assertIsNone(advise_guide_menu(STAGE, GUIDE, VISIBLE))

    def test_refusal_incomplete_response_and_transport_failure_leave_no_advice(self):
        for result in (
            response_body('I cannot map this.', kind='refusal'),
            response_body('{"indices": [1, 2, 0]}', status='incomplete'),
            b'malformed response',
            b' ' * (MAX_RESPONSE_BYTES + 1),
        ):
            with self.subTest(size=len(result)):
                self.response.read.return_value = result
                self.assertIsNone(advise_guide_menu(STAGE, GUIDE, VISIBLE))

        self.response.status = 429
        self.response.read.reset_mock()
        self.assertIsNone(advise_guide_menu(STAGE, GUIDE, VISIBLE))
        self.response.read.assert_not_called()

        self.client.getresponse.side_effect = TimeoutError
        self.assertIsNone(advise_guide_menu(STAGE, GUIDE, VISIBLE))


if __name__ == '__main__':
    unittest.main()
