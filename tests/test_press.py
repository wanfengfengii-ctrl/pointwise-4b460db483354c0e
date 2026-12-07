from concurrent.futures import ThreadPoolExecutor
from threading import Event

from tests import WorkshopCase


class PressTests(WorkshopCase):
    def test_front_records_real_paper(self):
        self.release()
        self.mount(direction='reverse')
        impression = self.strike('front', 'r-front')['impression']
        self.assertEqual(impression, {
            'impression_id': impression['impression_id'], 'order_id': 'A', 'sheet_id': 'S1',
            'request_id': 'r-front', 'face': 'front', 'direction': 'reverse',
            'points': [[0, 0], [3, 0]], 'position': [0, 0],
        })
        progress = self.progress()
        self.assertEqual((progress['state'], progress['impressions']), ('front_done', [impression]))
        self.assertEqual(self.receipt('r-front')['impression'], impression)

    def test_front_once(self):
        self.release()
        self.mount()
        first = self.strike('front', 'first')
        self.mount(direction='reverse')
        self.assertEqual(self.strike('front', 'first'), first)
        self.assertEqual(self.strike('front', 'new'), first)
        self.assertEqual(self.receipt('new')['impression']['request_id'], 'first')
        self.assertEqual(self.progress()['impressions'], [first['impression']])
        self.assertEqual(self.progress()['direction'], 'reverse')

    def test_paper_binding(self):
        self.release()
        self.release('B')
        self.mount('S1', direction='reverse')
        self.mount('S2')
        stamped = self.strike('front', 'f2', 'S2')['impression']
        self.assertEqual(stamped['sheet_id'], 'S2')
        self.assertEqual(self.progress('S1')['impressions'], [])
        self.assertEqual(self.progress('S2')['impressions'], [stamped])
        self.call(self.live.post('/mount', order_id='B', sheet_id='S1', direction='same'), 409)
        self.assertEqual(self.progress('S1'), {
            'order_id': 'A', 'sheet_id': 'S1', 'direction': 'reverse', 'state': 'mounted', 'impressions': [],
        })
        self.strike('front', 'unknown', 'S3', status=404)
        self.call(self.live.get('/sheet', request_id='unknown'), 404)

    def test_back_waits_for_front(self):
        self.release()
        self.mount()
        result = self.strike('back', 'b1', status=202)
        self.assert_pending_back(result, 'front_required', 'S1', 'b1')
        self.assertEqual(self.progress()['impressions'], [])
        self.assertEqual(self.progress()['state'], 'mounted')

    def test_pending_identity_and_retry_after_front(self):
        self.release()
        self.mount()
        self.mount('S2')
        result = self.strike('back', 'b1', status=202)
        self.assert_pending_back(result, 'front_required', 'S1', 'b1')
        self.assertEqual(self.strike('back', 'b1', 'S2', status=409)['error'], 'request_identity_mismatch')
        self.strike('front', 'b1', status=409)
        self.assertEqual(self.progress('S2')['impressions'], [])
        self.assertIsNone(self.receipt('b1')['impression'])
        self.strike('front', 'f1')
        result = self.strike('back', 'b1')['impression']
        self.assertEqual((result['position'], result['points']), ([1, 0], [[1, 0]]))
        self.assertEqual(self.receipt('b1')['impression'], result)
        self.assertEqual([i['face'] for i in self.progress()['impressions']], ['front', 'back'])

    def test_remount_before_back(self):
        self.release()
        self.mount()
        self.strike('front', 'f1')
        proof = self.call(self.live.post('/proof', order_id='A', direction='same', front_points=[[0, 0], [3, 0]]))
        self.assertEqual(proof['position'], [1, 0])
        self.mount(direction='reverse')
        back = self.strike('back', 'b1')['impression']
        self.assertEqual((back['direction'], back['position'], back['points']), ('reverse', [0, 0], [[4, 0]]))
        self.assertEqual([i for i in self.progress()['impressions'] if i['face'] == 'back'], [back])
        self.assertEqual(self.receipt('b1')['impression'], back)

    def test_remount_after_preflight(self):
        entered = Event()
        proceed = Event()
        observed = []

        def hold(identity, sheet):
            if identity.request_id == 'late':
                observed.append((sheet.direction.value, [list(p) for p in sheet.first('front').points]))
                entered.set()
                if not proceed.wait(10):
                    raise TimeoutError('test did not release the checked request')

        self.live.close()
        self.live = self.make_workshop(before_back_write=hold)
        self.release()
        self.mount()
        self.strike('front', 'f1')
        with ThreadPoolExecutor(max_workers=1) as workers:
            waiting = workers.submit(self.live.post, '/back', order_id='A', sheet_id='S1', request_id='late')
            try:
                self.assertTrue(entered.wait(5), 'back request did not complete preflight')
                self.assertEqual(observed, [('same', [[0, 0], [3, 0]])])
                direction, points = observed[0]
                preliminary = self.call(self.live.post('/proof', order_id='A', direction=direction, front_points=points))
                self.assertEqual((preliminary['position'], preliminary['points']), ([1, 0], [[1, 0]]))
                self.mount(direction='reverse')
                self.assertEqual([i['face'] for i in self.progress()['impressions']], ['front'])
            finally:
                proceed.set()
            back = self.call(waiting.result(timeout=10))['impression']
        self.assertEqual((back['direction'], back['position'], back['points']), ('reverse', [0, 0], [[4, 0]]))
        self.assertEqual(self.progress()['impressions'][1:], [back])
        self.assertEqual(self.receipt('late')['impression'], back)

    def test_same_advice_distinct_permits(self):
        self.release('A', front=[[0, 0]], offsets=[[0, 0], [1, 0]])
        self.release('B', front=[[0, 0]], offsets=[[0, 0]])
        for order_id, sheet_id in (('A', 'S1'), ('B', 'S2')):
            proof = self.call(self.live.post('/proof', order_id=order_id, direction='reverse', front_points=[[0, 0]]))
            self.assertEqual((proof['position'], proof['points']), ([0, 0], [[4, 0]]))
            self.mount(sheet_id, order_id=order_id)
            self.strike('front', f'{sheet_id}-front', sheet_id, order_id=order_id)
        a = self.strike('back', 'a-back')['impression']
        self.assertEqual((a['direction'], a['position'], a['points']), ('same', [1, 0], [[1, 0]]))
        self.assertEqual(self.progress()['impressions'][1:], [a])
        self.assertEqual(self.receipt('a-back')['impression'], a)
        blocked = self.strike('back', 'b-back', 'S2', order_id='B', status=202)
        self.assert_pending_back(blocked, 'no_placement', 'S2', 'b-back')

    def test_only_approved_placement_blocked(self):
        self.release(offsets=[[1, 0]])
        self.mount(direction='reverse')
        front = self.strike('front', 'f1')['impression']
        outcome = self.strike('back', 'b1', status=202)
        self.assert_pending_back(outcome, 'no_placement', 'S1', 'b1')
        self.assertEqual(self.progress()['impressions'], [front])
        self.mount(direction='same')
        resumed = self.strike('back', 'b1')['impression']
        self.assertEqual((resumed['position'], resumed['points']), ([1, 0], [[1, 0]]))

    def test_later_point_collision(self):
        self.release(front=[[2, 0]], back=[[0, 0], [2, 0]], offsets=[[0, 0]])
        self.mount()
        front = self.strike('front', 'f1')['impression']
        outcome = self.strike('back', 'b1', status=202)
        self.assert_pending_back(outcome, 'no_placement', 'S1', 'b1')
        self.assertEqual(self.progress()['impressions'], [front])

    def test_empty_art_still_requires_actual_front(self):
        self.release(front=[], back=[], offsets=[[0, 0]])
        self.mount()
        self.assert_pending_back(self.strike('back', 'b1', status=202), 'front_required', 'S1', 'b1')
        self.assertEqual(self.strike('front', 'f1')['impression']['points'], [])
        self.assertEqual(self.strike('back', 'b1')['impression']['points'], [])
        self.assertEqual(self.progress()['state'], 'both_done')

    def test_back_retry_returns_first_impression(self):
        self.release()
        for sheet_id in ('S1', 'S2'):
            self.mount(sheet_id)
            self.strike('front', f'f-{sheet_id}', sheet_id)
        first = self.strike('back', 'r')
        self.assertEqual(self.strike('back', 'r'), first)
        failure = self.strike('back', 'r', 'S2', status=409)
        self.assertEqual(failure['error'], 'request_identity_mismatch')
        self.assertEqual(self.progress()['impressions'][1:], [first['impression']])
        self.assertEqual([i['face'] for i in self.progress('S2')['impressions']], ['front'])
        self.assertEqual(self.receipt('r')['impression'], first['impression'])

    def test_new_request_same_face(self):
        self.release()
        self.mount()
        self.strike('front', 'f1')
        with ThreadPoolExecutor(max_workers=2) as workers:
            pending = [workers.submit(self.live.post, '/back', order_id='A', sheet_id='S1', request_id=number)
                       for number in ('one', 'two')]
            first, second = [self.call(future.result(timeout=10)) for future in pending]
        self.assertEqual(first, second)
        self.assertIn(first['impression']['request_id'], ('one', 'two'))
        self.assertEqual(self.progress()['impressions'][1:], [first['impression']])
        for number in ('one', 'two'):
            self.assertEqual(self.receipt(number)['impression'], first['impression'])
