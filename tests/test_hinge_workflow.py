import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from tests import LiveWorkshop, order_data


def hinge_order(order_id, *, offsets, front=None, width=3, height=1):
    return {
        'order_id': order_id,
        'width': width,
        'height': height,
        'artwork': {'front': [] if front is None else front, 'back': [[0, 0]]},
        'allowed_offsets': offsets,
    }


class HingeCase(TestCase):
    policy = 'before_a'

    def setUp(self):
        self.directory = TemporaryDirectory(prefix='hinge-')
        self.addCleanup(self.directory.cleanup)
        root = Path(self.directory.name)
        self.secondary = LiveWorkshop(root / 'b.sqlite', role='secondary',
                                      hinge_policy=self.policy)
        self.secondary.start()
        self.addCleanup(self.secondary.close)
        port = self.secondary.server.server_port
        self.primary = LiveWorkshop(
            root / 'a.sqlite', role='primary',
            peer_url=f'http://127.0.0.1:{port}', hinge_policy=self.policy,
        )
        self.primary.start()
        self.addCleanup(self.primary.close)

    def call(self, response, status=200):
        actual, body = response
        self.assertEqual(actual, status, body)
        return body

    def release_pair(self, *, a_offsets=((0, 0),),
                     b_offsets=((0, 0), (2, 0), (1, 0)), front=None):
        self.call(self.primary.post('/release', **hinge_order(
            'O-A', offsets=list(a_offsets), front=front)), 201)
        self.call(self.secondary.post('/release', **hinge_order(
            'O-B', offsets=list(b_offsets), front=front)), 201)

    def prepare_sheets(self, *, a_direction='same', b_direction='same'):
        self.call(self.primary.post('/mount', order_id='O-A', sheet_id='A',
                                    direction=a_direction))
        self.call(self.secondary.post('/mount', order_id='O-B', sheet_id='B',
                                      direction=b_direction))
        self.call(self.primary.post('/front', order_id='O-A', sheet_id='A',
                                    request_id='A-front'))
        self.call(self.secondary.post('/front', order_id='O-B', sheet_id='B',
                                      request_id='B-front'))

    def register(self, pair_id='P1', *, a_dirs=('same', 'reverse'),
                 b_dirs=('same', 'reverse'), status=200):
        return self.call(self.primary.post('/hinge-pairs', pair_id=pair_id, policy=self.policy,
                                           a={'order_id': 'O-A', 'sheet_id': 'A',
                                              'directions': list(a_dirs)},
                                           b={'order_id': 'O-B', 'sheet_id': 'B',
                                              'directions': list(b_dirs)}), status)

    def claim(self, pair_id='P1', request_id='C1', status=200):
        return self.call(self.primary.post('/hinge-pairs/claim', pair_id=pair_id,
                                           request_id=request_id), status)

    def a_back(self, request_id='A-back', status=200):
        return self.call(self.primary.post('/hinge-pairs/back', pair_id='P1',
                                           request_id=request_id), status)

    def b_back(self, request_id='B-back', status=200):
        return self.call(self.secondary.post('/hinge-pairs/back', pair_id='P1',
                                             request_id=request_id), status)

    def finish_a(self, status=200, request_id='FA'):
        return self.call(self.primary.post('/hinge-pairs/finish', pair_id='P1',
                                           request_id=request_id, sheet_id='A'), status)

    def finish_b(self, *, front='B-front', back='B-back', status=200, request_id='FB'):
        return self.call(self.primary.post(
            '/hinge-pairs/finish', pair_id='P1', request_id=request_id, sheet_id='B',
            front_request_id=front, back_request_id=back), status)

    def mount(self, station, order_id, sheet_id, direction):
        return self.call(station.post('/mount', order_id=order_id,
                                      sheet_id=sheet_id, direction=direction))


class BeforeAWorkflowTests(HingeCase):
    policy = 'before_a'

    def test_full_pair_signs_opposite_edges_and_survives_primary_outage(self):
        self.release_pair()
        self.prepare_sheets()
        registered = self.register()
        self.assertEqual(registered, {
            'pair_id': 'P1',
            'a': {'order_id': 'O-A', 'sheet_id': 'A', 'directions': ['same', 'reverse']},
            'b': {'order_id': 'O-B', 'sheet_id': 'B', 'directions': ['same', 'reverse']},
        })

        # before_a: A cannot be back-pressed before the claim
        pending = self.a_back(status=202)
        self.assertEqual(pending['reason'], 'claim_required')
        self.claim()
        self.assertEqual(self.claim()['status'], 'claimed')

        # primary stops; secondary still presses and inspects its own first result
        self.primary.close()
        b_impression = self.b_back()['impression']
        self.assertEqual(b_impression['points'], [[1, 0]])
        self.assertEqual(self.call(self.secondary.get('/sheet', request_id='B-back'))
                         ['impression'], b_impression)
        self.primary.start()

        a_impression = self.a_back()['impression']
        self.assertEqual(a_impression['points'], [[0, 0]])
        # same request number replays the first impression, no new row
        self.assertEqual(self.a_back()['impression'], a_impression)

        a_finish = self.finish_a()
        self.assertEqual(a_finish['edge'], 'right')
        self.assertEqual(a_finish['station'], 'primary')
        self.assertEqual(a_finish['front']['request_id'], 'A-front')

        # B cannot be signed before its real two-face receipts are verified
        self.assertEqual(self.finish_b(back='C-missing', status=404)['error'],
                         'request_not_found')

        b_finish = self.finish_b()
        self.assertEqual(b_finish['edge'], 'left')
        self.assertEqual(b_finish['station'], 'secondary')
        self.assertEqual(b_finish['back'], b_impression)

        query = self.call(self.primary.get('/hinge-pairs', pair_id='P1'))
        self.assertTrue(query['claimed'])
        self.assertEqual([item['sheet_id'] for item in query['finished']], ['A', 'B'])

        # signed pieces are readable through the original pickup endpoint
        self.assertEqual(self.call(self.primary.get('/pickup', finished_id='F-A'))['edge'], 'right')
        self.assertEqual(self.call(self.primary.get('/pickup', finished_id='F-B'))['edge'], 'left')
        manifest = self.call(self.primary.get('/pickup', shift='day'))
        self.assertEqual([item['finished_id'] for item in manifest['finished']], ['F-A', 'F-B'])

    def test_reverse_mount_swaps_the_edges(self):
        self.release_pair()
        self.prepare_sheets(a_direction='reverse', b_direction='reverse')
        self.register()
        self.claim()
        a_impression = self.a_back()['impression']
        # reverse projects back offset [0,0] onto column width-1 = 2
        self.assertEqual(a_impression['direction'], 'reverse')
        self.assertEqual(a_impression['points'], [[2, 0]])
        a_finish = self.finish_a()
        self.assertEqual(a_finish['edge'], 'left')
        b_impression = self.b_back()['impression']
        # neutral placement under reverse: middle permit [1,0] projects to column 1
        self.assertEqual(b_impression['points'], [[1, 0]])
        b_finish = self.finish_b()
        self.assertEqual(b_finish['edge'], 'right')

    def test_claim_conflicts_when_b_cannot_stay_neutral(self):
        # without the middle permit, B has no placement keeping both columns clear
        self.release_pair(b_offsets=((0, 0), (2, 0)))
        self.prepare_sheets()
        self.register()
        conflict = self.claim(status=409)
        self.assertIn(conflict['error'], ('edge_uncovered', 'no_placement'))
        # nothing was claimed
        query = self.call(self.primary.get('/hinge-pairs', pair_id='P1'))
        self.assertFalse(query['claimed'])

    def test_claim_conflicts_when_a_direction_has_no_placement(self):
        # A with no permits at all cannot back-press in a registered direction
        self.release_pair(a_offsets=())
        self.prepare_sheets()
        conflict = self.register(status=409)
        self.assertEqual(conflict['error'], 'no_placement')
        self.assertEqual(self.call(self.primary.get('/hinge-pairs', pair_id='P1'), 404)
                         ['error'], 'pair_not_found')

    def test_only_registered_directions_may_press(self):
        self.release_pair()
        self.prepare_sheets()
        self.register(a_dirs=('same',), b_dirs=('same',))
        self.claim()
        self.mount(self.primary, 'O-A', 'A', 'reverse')
        self.assertEqual(self.a_back(status=409)['error'], 'direction_not_registered')

    def test_normal_back_and_finish_are_rejected_for_paired_sheets(self):
        self.release_pair()
        self.prepare_sheets()
        self.register()
        blocked_back = self.call(self.primary.post(
            '/back', order_id='O-A', sheet_id='A', request_id='X'), 409)
        self.assertEqual(blocked_back['error'], 'hinge_route_required')
        blocked_finish = self.call(self.primary.post(
            '/finish', order_id='O-A', sheet_id='A'), 409)
        self.assertEqual(blocked_finish['error'], 'hinge_route_required')

    def test_wrong_sheet_receipt_cannot_sign_b(self):
        self.release_pair()
        self.prepare_sheets()
        self.register()
        self.claim()
        self.a_back()
        self.b_back()
        self.finish_a()
        # a decoy sheet with its own real receipts on the secondary
        self.call(self.secondary.post('/release', **hinge_order('O-C', offsets=[(0, 0)])), 201)
        self.mount(self.secondary, 'O-C', 'C', 'same')
        self.call(self.secondary.post('/front', order_id='O-C', sheet_id='C',
                                      request_id='C-front'))
        self.call(self.secondary.post('/back', order_id='O-C', sheet_id='C',
                                      request_id='C-back'))
        mismatch = self.finish_b(back='C-back', status=409)
        self.assertEqual(mismatch['error'], 'receipt_mismatch')
        # B remains unsigned; A's record is untouched
        query = self.call(self.primary.get('/hinge-pairs', pair_id='P1'))
        self.assertEqual([item['sheet_id'] for item in query['finished']], ['A'])

    def test_b_cannot_be_signed_before_a(self):
        self.release_pair()
        self.prepare_sheets()
        self.register()
        self.claim()
        self.b_back()
        pending = self.finish_b(status=202)
        self.assertEqual(pending['reason'], 'a_finish_required')

    def test_restart_replays_without_extra_impressions_or_records(self):
        self.release_pair()
        self.prepare_sheets()
        self.register()
        self.claim()
        self.a_back()
        self.b_back()
        self.finish_a()
        self.finish_b()
        before = self.call(self.primary.get('/hinge-pairs', pair_id='P1'))
        self.secondary.restart('night')
        self.primary.restart('night')
        after = self.call(self.primary.get('/hinge-pairs', pair_id='P1'))
        self.assertEqual(after, before)
        # replaying successful requests returns the originals
        self.assertEqual(self.a_back()['impression']['request_id'], 'A-back')
        self.assertEqual(self.claim()['status'], 'claimed')
        query = self.call(self.primary.get('/hinge-pairs', pair_id='P1'))
        self.assertEqual(len(query['finished']), 2)
        # the sign-out shift is frozen in the snapshot, so the night shift list
        # is empty while the original day manifest still carries both pieces
        self.assertEqual(
            self.call(self.primary.get('/pickup', shift='night'))['finished'], [])
        day = self.call(self.primary.get('/pickup', shift='day'))['finished']
        self.assertEqual([item['finished_id'] for item in day], ['F-A', 'F-B'])

    def test_unknown_pair_and_bad_fields(self):
        self.assertEqual(
            self.call(self.primary.get('/hinge-pairs', pair_id='nope'), 404)['error'],
            'pair_not_found')
        bad = self.call(self.primary.post('/hinge-pairs', pair_id='P2', policy=self.policy,
                                          a={'order_id': 'O-A', 'sheet_id': 'A',
                                             'directions': ['sideways']},
                                          b={'order_id': 'O-B', 'sheet_id': 'B',
                                             'directions': ['same']}), 400)
        self.assertEqual(bad['error'], 'invalid_input')

    def test_dimension_mismatch_rejected(self):
        self.call(self.primary.post('/release', **hinge_order('O-A', offsets=[(0, 0)])), 201)
        self.call(self.secondary.post('/release', **order_data(
            'O-B', width=5, height=2, back=[[0, 0]], offsets=[[0, 0]])), 201)
        self.prepare_sheets()
        conflict = self.register(status=409)
        self.assertEqual(conflict['error'], 'dimension_mismatch')
        # neither station keeps a partial registration
        self.assertEqual(
            self.call(self.primary.get('/hinge-pairs', pair_id='P1'), 404)['error'],
            'pair_not_found')
        self.assertEqual(
            self.call(self.secondary.get('/hinge-pairs', pair_id='P1'), 404)['error'],
            'pair_not_found')

    def test_registration_replays_and_rejects_changed_parameters(self):
        self.release_pair()
        self.prepare_sheets()
        first = self.register()
        second = self.register()
        self.assertEqual(first, second)
        changed = self.call(self.primary.post(
            '/hinge-pairs', pair_id='P1', policy=self.policy,
            a={'order_id': 'O-A', 'sheet_id': 'A', 'directions': ['same']},
            b={'order_id': 'O-B', 'sheet_id': 'B', 'directions': ['same']}), 409)
        self.assertEqual(changed['error'], 'pair_identity_mismatch')

    def test_sheet_cannot_belong_to_two_pairs(self):
        self.release_pair()
        self.prepare_sheets()
        self.register('P1')
        conflict = self.register('P2', status=409)
        self.assertEqual(conflict['error'], 'sheet_already_paired')

    def test_request_number_cannot_change_parameters(self):
        self.release_pair()
        self.prepare_sheets()
        self.register()
        self.claim(request_id='C1')
        rebound = self.call(self.primary.post(
            '/hinge-pairs/claim', pair_id='P1', request_id='C1'), 200)
        self.assertEqual(rebound['status'], 'claimed')
        # a request number already used for another pair/kind cannot be reused
        other = self.call(self.primary.post(
            '/hinge-pairs/claim', pair_id='OTHER', request_id='C1'), 404)
        self.assertEqual(other['error'], 'pair_not_found')
        self.a_back(request_id='R1')
        # back request numbers are bound through the original receipts table
        swapped = self.call(self.primary.post(
            '/hinge-pairs/back', pair_id='P1', request_id='A-front'), 409)
        self.assertEqual(swapped['error'], 'request_identity_mismatch')


class AfterAWorkflowTests(HingeCase):
    policy = 'after_a'

    def test_claim_waits_for_a_back_then_fixes_b_edge(self):
        self.release_pair(b_offsets=((0, 0), (2, 0)))
        self.prepare_sheets()
        self.register()
        # after_a claim before A's back is pressed is pending
        self.assertEqual(self.claim(status=202)['reason'], 'a_back_required')
        a_impression = self.a_back()['impression']
        self.assertEqual(a_impression['points'], [[0, 0]])
        self.claim()
        query = self.call(self.primary.get('/hinge-pairs', pair_id='P1'))
        self.assertTrue(query['claimed'])
        # A same-direction lands in column 0, so B must keep the left edge clear
        b_impression = self.b_back()['impression']
        self.assertEqual(b_impression['points'], [[2, 0]])
        a_finish = self.finish_a()
        self.assertEqual(a_finish['edge'], 'right')
        b_finish = self.finish_b()
        self.assertEqual(b_finish['edge'], 'left')

    def test_reverse_a_drives_the_opposite_b_edge(self):
        self.release_pair(b_offsets=((0, 0), (2, 0)))
        self.prepare_sheets(a_direction='reverse')
        self.register()
        self.a_back()
        self.claim()
        b_impression = self.b_back()['impression']
        # B keeps the right edge clear: offset [0,0] stays at column 0
        self.assertEqual(b_impression['points'], [[0, 0]])
        self.finish_a()
        self.assertEqual(self.finish_b()['edge'], 'right')

    def test_claim_conflicts_when_b_cannot_cover_fixed_edge(self):
        # B only has the right-column placement; A fixes the left edge for B
        self.release_pair(b_offsets=((0, 0),))
        self.prepare_sheets()
        self.register()
        self.a_back()
        # A same -> A right edge -> B must keep left clear, but B only hits column 0
        conflict = self.claim(status=409)
        self.assertEqual(conflict['error'], 'edge_uncovered')

    def test_b_back_before_claim_is_pending(self):
        self.release_pair()
        self.prepare_sheets()
        self.register()
        self.assertEqual(self.b_back(status=202)['reason'], 'claim_required')


class PendingReceiptTests(HingeCase):
    policy = 'after_a'

    def test_claim_pending_request_identity_is_reusable(self):
        self.release_pair()
        self.prepare_sheets()
        self.register()
        # before A's back fixes the edge, the claim is pending
        pending = self.claim(status=202)
        self.assertEqual(pending['reason'], 'a_back_required')
        self.a_back()
        claimed = self.claim()
        self.assertEqual(claimed['status'], 'claimed')

    def test_pending_back_request_resumes_once_placement_opens(self):
        # width-7 after_a pair; B keeps the left edge clear.  The reverse mount is
        # registered and feasible, but the sheet is first mounted same-direction
        # where its only permit collides with a front point.
        self.call(self.primary.post('/release', **hinge_order(
            'O-A', offsets=[(0, 0)], width=7)), 201)
        self.call(self.secondary.post('/release', **hinge_order(
            'O-B', offsets=[(1, 0)], width=7, front=[[1, 0]])), 201)
        self.prepare_sheets(a_direction='same', b_direction='reverse')
        self.register(b_dirs=('reverse',))
        self.a_back()
        self.claim()
        impression = self.b_back()['impression']
        self.assertEqual(impression['points'], [[5, 0]])
        self.assertEqual(impression['request_id'], 'B-back')
        receipt = self.call(self.secondary.get('/sheet', request_id='B-back'))
        self.assertEqual(receipt['impression'], impression)


class OrdinaryWorkshopUnaffectedTests(TestCase):
    def test_single_role_has_no_hinge_routes(self):
        with TemporaryDirectory() as directory:
            live = LiveWorkshop(Path(directory) / 'single.sqlite').start()
            self.addCleanup(live.close)
            status, body = live.post('/hinge-pairs', pair_id='P', a={}, b={})
            self.assertEqual(status, 404)
            self.assertEqual(body['error'], 'route_not_found')
            status, _ = live.get('/hinge-pairs', pair_id='P')
            self.assertEqual(status, 404)


class PolicyMismatchTests(HingeCase):
    policy = 'before_a'

    def test_secondary_rejects_pair_from_a_different_policy(self):
        # bring up a second secondary configured for after_a
        root = Path(self.directory.name)
        other = LiveWorkshop(root / 'b-other.sqlite', role='secondary',
                             hinge_policy='after_a')
        other.start()
        self.addCleanup(other.close)
        mismatched = LiveWorkshop(
            root / 'a-other.sqlite', role='primary', hinge_policy='before_a',
            peer_url=f'http://127.0.0.1:{other.server.server_port}',
        )
        mismatched.start()
        self.addCleanup(mismatched.close)
        self.call(mismatched.post('/release', **hinge_order('O-A', offsets=[(0, 0)])), 201)
        self.call(other.post('/release', **hinge_order('O-B', offsets=[(1, 0)])), 201)
        for station, sheet in ((mismatched, 'A'), (other, 'B')):
            self.call(station.post('/mount', order_id=f'O-{sheet}', sheet_id=sheet,
                                   direction='same'))
            self.call(station.post('/front', order_id=f'O-{sheet}', sheet_id=sheet,
                                   request_id=f'{sheet}-front'))
        conflict = self.call(mismatched.post(
            '/hinge-pairs', pair_id='PM', policy='before_a',
            a={'order_id': 'O-A', 'sheet_id': 'A', 'directions': ['same']},
            b={'order_id': 'O-B', 'sheet_id': 'B', 'directions': ['same']}), 409)
        self.assertEqual(conflict['error'], 'policy_mismatch')


if __name__ == '__main__':
    unittest.main()
