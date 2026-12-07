import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from production.http import create_server


def order_data(order_id='A', *, front=None, back=None, offsets=None, width=5, height=1):
    return {
        'order_id': order_id,
        'width': width,
        'height': height,
        'artwork': {
            'front': [[0, 0], [3, 0]] if front is None else front,
            'back': [[0, 0]] if back is None else back,
        },
        'allowed_offsets': [[0, 0], [1, 0]] if offsets is None else offsets,
    }


class LiveWorkshop:
    def __init__(self, database, *, shift='day', before_back_write=None,
                 role='single', peer_url=None, hinge_policy='before_a'):
        self.database = database
        self.shift = shift
        self.before_back_write = before_back_write
        self.role = role
        self.peer_url = peer_url
        self.hinge_policy = hinge_policy
        self.server = None
        self.thread = None

    def start(self):
        self.server = create_server(
            self.database, shift=self.shift, before_back_write=self.before_back_write,
            role=self.role, peer_url=self.peer_url, hinge_policy=self.hinge_policy,
        )
        self.thread = Thread(target=self.server.serve_forever, kwargs={'poll_interval': 0.01})
        self.thread.start()
        return self

    def close(self):
        if self.server is not None:
            self.server.shutdown()
            self.thread.join()
            self.server.server_close()
            self.server = None
            self.thread = None

    def restart(self, shift):
        self.close()
        self.shift = shift
        return self.start()

    def _call(self, route, *, data=None, query=None):
        url = f'http://127.0.0.1:{self.server.server_port}{route}'
        if query is not None:
            url += '?' + urlencode(query)
        request = Request(url) if data is None else Request(
            url, data=json.dumps(data).encode('utf-8'), headers={'Content-Type': 'application/json'}
        )
        try:
            response = urlopen(request, timeout=10)
        except HTTPError as error:
            response = error
        with response:
            return response.status, json.load(response)

    def get(self, route, **query):
        return self._call(route, query=query)

    def post(self, route, **data):
        return self._call(route, data=data)


class WorkshopCase(TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory(prefix='touchpress-')
        self.addCleanup(self.directory.cleanup)
        self.database = Path(self.directory.name) / 'workshop.sqlite'
        self.live = self.make_workshop()

    def make_workshop(self, *, before_back_write=None):
        live = LiveWorkshop(self.database, before_back_write=before_back_write).start()
        self.addCleanup(live.close)
        return live

    def call(self, response, status=200):
        actual_status, data = response
        self.assertEqual(actual_status, status, data)
        return data

    def release(self, order_id='A', **changes):
        return self.call(self.live.post('/release', **order_data(order_id, **changes)), 201)

    def mount(self, sheet_id='S1', *, order_id='A', direction='same'):
        return self.call(self.live.post('/mount', order_id=order_id, sheet_id=sheet_id, direction=direction))

    def strike(self, face, request_id, sheet_id='S1', *, order_id='A', status=200):
        return self.call(
            self.live.post('/' + face, order_id=order_id, sheet_id=sheet_id, request_id=request_id), status,
        )

    def progress(self, sheet_id='S1'):
        return self.call(self.live.get('/sheet', sheet_id=sheet_id))

    def receipt(self, request_id):
        return self.call(self.live.get('/sheet', request_id=request_id))

    def finish(self, sheet_id='S1', *, order_id='A', status=200):
        return self.call(self.live.post('/finish', order_id=order_id, sheet_id=sheet_id), status)

    def assert_pending_back(self, outcome, reason, sheet_id, request_id):
        self.assertEqual(outcome, {'status': 'pending', 'reason': reason, 'impression': None})
        self.assertNotIn('back', [item['face'] for item in self.progress(sheet_id)['impressions']])
        receipt = self.receipt(request_id)
        self.assertEqual((receipt['status'], receipt['impression']), ('pending', None))
        self.assertEqual((receipt['sheet_id'], receipt['face']), (sheet_id, 'back'))
