import json
import sys
import unittest
from pathlib import Path

from tests import WorkshopCase, order_data


SAMPLE = Path(__file__).resolve().parents[1] / 'samples' / 'workshop-day.json'


class WorkflowTests(WorkshopCase):
    def test_workshop_day(self):
        sample = json.loads(SAMPLE.read_text(encoding='utf-8'))
        order = sample['release']
        order_id = order['order_id']
        sheet_id = sample['sheet_id']
        front_request = sample['front_request']
        back_request = sample['back_request']
        issued = self.call(self.live.post('/release', **order), 201)
        self.assertEqual(issued, {'status': 'released', **order})
        self.call(self.live.post('/release', **order_data('outside', front=[[5, 0]])), 400)
        self.call(self.live.get('/release', order_id='outside'), 404)
        self.assertEqual(self.call(self.live.get('/release', order_id=order_id)), order)

        advice_input = {'order_id': order_id, 'direction': 'same', 'front_points': order['artwork']['front']}
        proof = self.call(self.live.post('/proof', **advice_input))
        proof_expected = {
            'order_id': order_id, 'direction': 'same', 'status': 'suggested',
            'position': [1, 0], 'points': [[1, 0]],
        }
        self.assertEqual(proof, proof_expected)
        mounted = self.mount(sheet_id, order_id=order_id)
        self.assertEqual((mounted['sheet_id'], mounted['direction'], mounted['impressions']), (sheet_id, 'same', []))
        pending = self.strike('back', back_request, sheet_id, order_id=order_id, status=202)
        self.assert_pending_back(pending, 'front_required', sheet_id, back_request)
        front = self.strike('front', front_request, sheet_id, order_id=order_id)['impression']
        self.assertEqual((front['points'], front['direction'], front['position']), ([[0, 0], [3, 0]], 'same', [0, 0]))
        self.mount(sheet_id, order_id=order_id, direction='reverse')
        back = self.strike('back', back_request, sheet_id, order_id=order_id)['impression']
        back_expected = {'direction': 'reverse', 'position': [0, 0], 'points': [[4, 0]]}
        back_actual = {key: back[key] for key in back_expected}
        self.assertEqual(back_actual, back_expected)
        self.assertEqual((back['sheet_id'], back['request_id']), (sheet_id, back_request))

        self.release('restricted', offsets=[[1, 0]])
        self.mount('S2', order_id='restricted', direction='reverse')
        self.strike('front', 'restricted-front', 'S2', order_id='restricted')
        blocked = self.strike('back', 'restricted-back', 'S2', order_id='restricted', status=202)
        self.assert_pending_back(blocked, 'no_placement', 'S2', 'restricted-back')
        self.finish('S2', order_id='restricted', status=202)
        self.assertEqual(self.progress(sheet_id)['impressions'], [front, back])
        self.assertEqual(self.strike('back', back_request, sheet_id, order_id=order_id)['impression'], back)
        self.strike('back', back_request, 'S2', order_id=order_id, status=409)

        finished = self.finish(sheet_id, order_id=order_id)
        day = self.call(self.live.get('/pickup', shift='day'))
        manifest_expected = {'shift': 'day', 'finished': [
            {'finished_id': f'F-{sheet_id}', 'order_id': order_id, 'sheet_id': sheet_id},
        ]}
        self.assertEqual(day, manifest_expected)
        self.live.restart('night')
        picked = self.call(self.live.get('/pickup', finished_id=finished['finished_id']))
        self.assertEqual(picked, finished)
        self.assertEqual((picked['front'], picked['back']), (front, back))
        self.assertEqual(self.receipt(back_request)['impression'], back)
        self.assertEqual(self.call(self.live.get('/pickup', shift='day')), manifest_expected)
        self.assertEqual(self.call(self.live.get('/pickup', shift='night')), {'shift': 'night', 'finished': []})

        self.scenario(
            'v1', advice_input, proof_expected, proof,
            {'sheet_id': sheet_id, 'direction': 'same', 'impressions': []},
            {key: mounted[key] for key in ('sheet_id', 'direction', 'impressions')},
            ['layout/proof.py', 'layout/placements.py', 'production/dispatch.py', 'press/mounting.py'],
            'At width five and same direction, x=0 is occupied and x=1 is free. Mounting creates no impression.',
        )
        self.scenario(
            'v5', {'release': order, 'proof_direction': 'same', 'press_direction': 'reverse'},
            back_expected, back_actual, {**back_expected, 'request_id': back_request},
            {key: picked['back'][key] for key in (*back_expected, 'request_id')},
            ['layout/orientation.py', 'layout/placements.py', 'press/back.py', 'production/dispatch.py', 'delivery/archive.py'],
            'At width five, reverse sends offsets zero and one to x=4 and x=3. The first is free and must also be the archived back.',
        )
        finished_expected = {
            'finished_id': f'F-{sheet_id}', 'sheet_id': sheet_id, 'shift': 'day',
            'front': [[0, 0], [3, 0]], 'back': [[4, 0]],
            'front_request': front_request, 'back_request': back_request,
        }
        picked_actual = {
            'finished_id': picked['finished_id'], 'sheet_id': picked['sheet_id'], 'shift': picked['shift'],
            'front': picked['front']['points'], 'back': picked['back']['points'],
            'front_request': picked['front']['request_id'], 'back_request': picked['back']['request_id'],
        }
        self.scenario(
            'v7', {'finished_id': finished['finished_id'], 'restart_shift': 'night'},
            finished_expected, picked_actual, manifest_expected, day,
            ['delivery/inspection.py', 'delivery/archive.py', 'delivery/pickup.py', 'delivery/shift.py'],
            'Read back the one finished sample. Its first front and back and its original shift must survive restart.',
        )

    def scenario(self, case_id, input_data, expected, actual, downstream_expected, downstream_actual, paths, oracle):
        self.assertEqual(actual, expected)
        self.assertEqual(downstream_actual, downstream_expected)
        print('POINTWISE_SCENARIO ' + json.dumps({
            'case_id': case_id, 'input': input_data, 'expected': expected, 'actual': actual,
            'downstream_expected': downstream_expected, 'downstream_actual': downstream_actual,
            'code_paths': paths, 'oracle': oracle,
        }, ensure_ascii=False, sort_keys=True))


if __name__ == '__main__':
    if sys.argv[1:] == ['--demo']:
        unittest.main(argv=[sys.argv[0]], defaultTest='WorkflowTests.test_workshop_day')
    else:
        unittest.main()
