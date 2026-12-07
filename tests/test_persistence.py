from production.http import initialize_database
from production.storage import write_transaction
from tests import WorkshopCase


class PersistenceTests(WorkshopCase):
    def test_reinitialize(self):
        self.release()
        self.mount()
        self.strike('front', 'f1')
        self.mount(direction='reverse')
        self.strike('back', 'b1')
        self.mount(direction='same')
        finished = self.finish()
        self.mount('S2', direction='reverse')
        waiting = self.strike('back', 'b2', 'S2', status=202)
        self.assert_pending_back(waiting, 'front_required', 'S2', 'b2')

        targets = [
            ('/release', {'order_id': 'A'}),
            ('/sheet', {'sheet_id': 'S1'}),
            ('/sheet', {'sheet_id': 'S2'}),
            ('/sheet', {'request_id': 'f1'}),
            ('/sheet', {'request_id': 'b1'}),
            ('/sheet', {'request_id': 'b2'}),
            ('/pickup', {'finished_id': finished['finished_id']}),
            ('/pickup', {'shift': 'day'}),
        ]
        before = [self.call(self.live.get(route, **query)) for route, query in targets]
        self.live.close()
        initialize_database(self.database)
        initialize_database(self.database)
        self.live.restart('night')
        after = [self.call(self.live.get(route, **query)) for route, query in targets]
        self.assertEqual(after, before)
        self.strike('front', 'f2', 'S2')
        back = self.strike('back', 'b2', 'S2')['impression']
        self.assertEqual((back['direction'], back['position'], back['points']), ('reverse', [0, 0], [[4, 0]]))
        self.assertEqual(self.finish('S2')['shift'], 'night')
        self.assertEqual(self.call(self.live.get('/pickup', shift='day')), before[-1])

    def test_back_and_success_binding_roll_back_together(self):
        self.release()
        self.mount()
        result = self.strike('back', 'b1', status=202)
        self.assert_pending_back(result, 'front_required', 'S1', 'b1')
        front = self.strike('front', 'f1')['impression']
        with write_transaction(self.database) as connection:
            connection.execute('''
                CREATE TRIGGER reject_test_binding BEFORE UPDATE OF impression_id ON requests
                WHEN NEW.request_id = 'b1' AND NEW.impression_id IS NOT NULL
                BEGIN
                    SELECT RAISE(ABORT, 'cannot save receipt');
                END
            ''')
        failed = self.strike('back', 'b1', status=500)
        self.assertEqual(failed['error'], 'storage_failed')
        self.assertEqual(self.progress()['impressions'], [front])
        self.assertEqual(self.receipt('b1')['status'], 'pending')
        self.assertIsNone(self.receipt('b1')['impression'])
        self.finish(status=202)
        with write_transaction(self.database) as connection:
            connection.execute('DROP TRIGGER reject_test_binding')
        fixed = self.strike('back', 'b1')['impression']
        self.assertEqual(self.progress()['impressions'], [front, fixed])
        self.assertEqual(self.receipt('b1')['impression'], fixed)
        self.assertEqual(self.finish()['back'], fixed)
