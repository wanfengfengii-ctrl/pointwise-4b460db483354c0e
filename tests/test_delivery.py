from tests import WorkshopCase


class DeliveryTests(WorkshopCase):
    def complete(self, sheet_id, direction='same'):
        self.mount(sheet_id, direction=direction)
        front = self.strike('front', f'{sheet_id}-front', sheet_id)['impression']
        back = self.strike('back', f'{sheet_id}-back', sheet_id)['impression']
        return front, back

    def test_pickup_after_restart(self):
        self.release()
        front, back = self.complete('S1', direction='reverse')
        self.assertEqual((front['direction'], front['points']), ('reverse', [[0, 0], [3, 0]]))
        self.assertEqual((back['direction'], back['position'], back['points']), ('reverse', [0, 0], [[4, 0]]))
        self.mount(direction='same')
        finished = self.finish()
        self.assertEqual(finished['finished_id'], 'F-S1')
        self.assertEqual((finished['front'], finished['back']), (front, back))
        self.live.restart('night')
        self.assertEqual(self.call(self.live.get('/pickup', finished_id=finished['finished_id'])), finished)
        self.assertEqual(self.strike('back', 'S1-back')['impression'], back)
        self.assertEqual(self.receipt('S1-back')['impression'], back)
        self.assertEqual(self.progress()['direction'], 'same')
        self.assertEqual(self.progress()['impressions'], [front, back])
        self.call(self.live.get('/pickup', finished_id='unknown'), 404)

    def test_repeat_finish_and_shift_snapshot(self):
        self.release()
        self.complete('Z')
        self.complete('A')
        day_z = self.finish('Z')
        day_a = self.finish('A')
        day_list = self.call(self.live.get('/pickup', shift='day'))
        self.assertEqual(day_list, {'shift': 'day', 'finished': [
            {'finished_id': 'F-Z', 'order_id': 'A', 'sheet_id': 'Z'},
            {'finished_id': 'F-A', 'order_id': 'A', 'sheet_id': 'A'},
        ]})
        self.live.restart('night')
        self.assertEqual(self.finish('Z'), day_z)
        self.assertEqual(self.finish('A'), day_a)
        self.complete('N')
        night = self.finish('N')
        self.assertEqual(night['shift'], 'night')
        self.assertEqual(self.call(self.live.get('/pickup', shift='night')), {'shift': 'night', 'finished': [
            {'finished_id': 'F-N', 'order_id': 'A', 'sheet_id': 'N'},
        ]})
        self.assertEqual(self.call(self.live.get('/pickup', shift='day')), day_list)

    def test_incomplete_sheet_stays_pending(self):
        self.release()
        self.release('B')
        self.complete('ready')
        finished = self.finish('ready')
        self.mount('half')
        only_front = self.strike('front', 'half-front', 'half')['impression']
        pending = self.finish('half', status=202)
        self.assertEqual(pending, {
            'status': 'pending', 'reason': 'faces_incomplete', 'finished_id': None,
            'order_id': 'A', 'sheet_id': 'half',
        })
        self.assertEqual(self.progress('half')['impressions'], [only_front])
        self.finish('half', order_id='B', status=409)
        self.finish('ready', order_id='B', status=409)
        self.call(self.live.get('/pickup', finished_id='F-half'), 404)
        self.assertEqual(self.call(self.live.get('/pickup', shift='day')), {'shift': 'day', 'finished': [
            {'finished_id': finished['finished_id'], 'order_id': 'A', 'sheet_id': 'ready'},
        ]})
