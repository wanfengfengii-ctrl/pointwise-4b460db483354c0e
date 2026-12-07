from tests import WorkshopCase, order_data


class OrderTests(WorkshopCase):
    def test_release_and_proof(self):
        order = order_data()
        self.assertEqual(self.release(), {'status': 'released', **order})
        self.assertEqual(self.call(self.live.get('/release', order_id='A')), order)
        proof = self.call(self.live.post('/proof', order_id='A', direction='same', front_points=[[3, 0], [0, 0]]))
        self.assertEqual(proof, {
            'order_id': 'A', 'direction': 'same', 'status': 'suggested',
            'position': [1, 0], 'points': [[1, 0]],
        })
        self.call(self.live.get('/sheet', sheet_id='S1'), 404)
        self.assertEqual(self.call(self.live.get('/release', order_id='A')), order)

    def test_reject_outside_grid(self):
        order = self.release()
        rejected = self.call(self.live.post('/release', **order_data('bad', front=[[5, 0]])), 400)
        self.assertEqual(rejected['error'], 'invalid_input')
        self.call(self.live.get('/release', order_id='bad'), 404)
        self.call(self.live.post('/mount', order_id='bad', sheet_id='S1', direction='same'), 404)
        self.call(self.live.post('/release', **order_data('A', front=[[5, 0]])), 400)
        self.assertEqual(self.call(self.live.get('/release', order_id='A')), order_data())
        self.assertEqual(order['artwork']['front'], [[0, 0], [3, 0]])
        self.call(self.live.post('/release', **order_data('A', offsets=[])), 409)
        self.assertEqual(self.call(self.live.get('/release', order_id='A')), order_data())

    def test_malformed_permit_and_artwork(self):
        samples = [
            {'allowed_offsets': None},
            {'allowed_offsets': [[0]]},
            {'allowed_offsets': [[True, 0]]},
            {'allowed_offsets': [[0.0, 1]]},
            {'width': True},
            {'height': 0},
            {'artwork': {'front': []}},
            {'artwork': {'front': [], 'back': [[0, None]]}},
        ]
        for override in samples:
            with self.subTest(override=override):
                self.call(self.live.post('/release', **(order_data('bad') | override)), 400)
                self.call(self.live.get('/release', order_id='bad'), 404)
        no_offsets = order_data('bad')
        del no_offsets['allowed_offsets']
        self.call(self.live.post('/release', **no_offsets), 400)
        self.call(self.live.get('/release', order_id='bad'), 404)

    def test_priority_order(self):
        self.release(front=[[0, 0]], offsets=[[2, 0], [1, 0]])
        proof = self.call(self.live.post('/proof', order_id='A', direction='same', front_points=[[0, 0]]))
        self.assertEqual((proof['position'], proof['points']), ([2, 0], [[2, 0]]))
        self.mount()
        self.strike('front', 'a-front')
        actual = self.strike('back', 'a-back')['impression']
        self.assertEqual((actual['position'], actual['points']), ([2, 0], [[2, 0]]))

    def test_outside_candidate(self):
        self.release(front=[], back=[[0, 0], [3, 0]], offsets=[[2, 0], [1, 0]])
        proof = self.call(self.live.post('/proof', order_id='A', direction='same', front_points=[]))
        self.assertEqual((proof['position'], proof['points']), ([1, 0], [[1, 0], [4, 0]]))

    def test_no_placement_and_proof_errors(self):
        self.release(offsets=[])
        self.assertEqual(self.call(self.live.post('/proof', order_id='A', direction='reverse', front_points=[])), {
            'order_id': 'A', 'direction': 'reverse', 'status': 'no_placement', 'position': None, 'points': None,
        })
        self.call(self.live.post('/proof', order_id='A', direction='other', front_points=[]), 400)
        self.call(self.live.post('/proof', order_id='A', direction='same', front_points=[[5, 0]]), 400)
        self.call(self.live.post('/proof', order_id='unknown', direction='same', front_points=[]), 404)
