import argparse
import json
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from delivery.archive import initialize_archive
from delivery.finish import finish_sheet
from delivery.pickup import pickup_finished
from delivery.shift import get_shift_manifest
from hinge.peer import PeerClient, PeerPending
from hinge.service import (
    HingePending,
    claim_primary,
    claim_secondary,
    finish_primary,
    is_hinge_sheet,
    press_primary_back,
    press_secondary_back,
    query_pair,
    register_primary,
    register_secondary,
)
from hinge.store import initialize_hinge
from hinge.validation import parse_policy
from layout.orientation import parse_direction
from orders.catalog import get_order, initialize_catalog
from orders.release import release_order
from press.impressions import initialize_impressions
from press.sheets import initialize_sheets
from production.assignment import initialize_assignments
from production.dispatch import BackPreflight, assign_and_mount, request_proof, submit_back, submit_front
from production.progress import get_progress, lookup_request
from production.receipts import initialize_receipts
from production.storage import Conflict, DatabasePath, NotFound, WorkshopError, read_transaction, write_transaction

SINGLE = 'single'
PRIMARY = 'primary'
SECONDARY = 'secondary'
ROLES = (SINGLE, PRIMARY, SECONDARY)
HINGE_GET_PATHS = ('/hinge-pairs',)
HINGE_POST_PATHS = (
    '/hinge-pairs',
    '/hinge-pairs/claim',
    '/hinge-pairs/back',
    '/hinge-pairs/finish',
    '/hinge-pairs/register',
)


def initialize_database(database: DatabasePath) -> None:
    with write_transaction(database) as connection:
        initialize_catalog(connection)
        initialize_assignments(connection)
        initialize_sheets(connection)
        initialize_impressions(connection)
        initialize_receipts(connection)
        initialize_archive(connection)
        initialize_hinge(connection)


def _required(data: dict, field: str):
    if field not in data:
        raise ValueError(f'missing field {field}')
    return data[field]


def _identifier(value: object, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'{label} must be a nonempty string')
    value.encode('utf-8')
    return value


def _id(data: dict, field: str) -> str:
    return _identifier(_required(data, field), field)


def _integer(data: dict, field: str) -> int:
    value = _required(data, field)
    if type(value) is not int:
        raise ValueError(f'{field} must be an integer')
    return value


def _reject_constant(value: str):
    raise ValueError(f'{value} is not a JSON number')


class WorkshopServer(ThreadingHTTPServer):
    def __init__(
        self,
        database: DatabasePath,
        port: int,
        shift: str,
        before_back_write: BackPreflight | None,
        role: str = SINGLE,
        peer: PeerClient | None = None,
        policy: str = 'before_a',
    ):
        self.database = database
        self.shift = shift
        self.before_back_write = before_back_write
        self.role = role
        self.peer = peer
        self.policy = policy
        super().__init__(('127.0.0.1', port), WorkshopRequestHandler)


class WorkshopRequestHandler(BaseHTTPRequestHandler):
    server: WorkshopServer

    def do_GET(self) -> None:
        self._handle(self._get)

    def do_POST(self) -> None:
        self._handle(self._post)

    def _handle(self, dispatch) -> None:
        try:
            target = urlsplit(self.path)
            status, response = dispatch(target)
        except (HingePending, PeerPending) as exc:
            if isinstance(exc, PeerPending):
                status, response = 202, {
                    'status': 'pending', 'reason': exc.code,
                    'message': str(exc), 'peer': exc.payload,
                }
            else:
                response = {
                    'status': 'pending', 'reason': exc.code, 'message': str(exc),
                }
                response.update(exc.details)
                status = 202
        except WorkshopError as exc:
            status, response = exc.status, {'error': exc.code, 'message': str(exc)}
        except ValueError as exc:
            status, response = 400, {'error': 'invalid_input', 'message': str(exc)}
        except sqlite3.Error as exc:
            if getattr(exc, 'sqlite_errorcode', None) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                status, response = 503, {'error': 'storage_busy', 'message': 'retry the request'}
            else:
                self.log_error('Database operation failed: %s', exc)
                status, response = 500, {'error': 'storage_failed', 'message': 'operation could not be saved'}
        except Exception as exc:
            self.log_error('Unhandled failure: %s', exc)
            status, response = 500, {'error': 'internal_failed', 'message': 'operation could not be completed'}
        self._send(status, response)

    def _send(self, status: int, data: dict) -> None:
        payload = json.dumps(data, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def _body(self) -> dict:
        lengths = self.headers.get_all('Content-Length', [])
        if len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdigit():
            raise ValueError('a single decimal Content-Length is required')
        length = int(lengths[0])
        if length == 0:
            raise ValueError('a JSON body is required')
        raw = self.rfile.read(length)
        if len(raw) != length:
            raise ValueError('request body was truncated')
        decoded = json.loads(raw.decode('utf-8'), parse_constant=_reject_constant)
        if not isinstance(decoded, dict):
            raise ValueError('request body must be a JSON object')
        return decoded

    def _get(self, target) -> tuple[int, dict]:
        query = parse_qs(target.query, keep_blank_values=True, encoding='utf-8', errors='strict')
        if target.path == '/hinge-pairs':
            return self._hinge_get(target, query)
        if len(query) != 1 or any(len(values) != 1 for values in query.values()):
            if target.path not in ('/release', '/sheet', '/pickup'):
                raise NotFound('route_not_found', 'unknown endpoint')
            raise ValueError('exactly one query argument is required')
        key, values = next(iter(query.items()))
        value = _identifier(values[0], key)
        database = self.server.database
        if target.path == '/release' and key == 'order_id':
            with read_transaction(database) as connection:
                return 200, get_order(connection, value).public()
        if target.path == '/sheet':
            if key == 'sheet_id':
                return 200, get_progress(database, value).public()
            if key == 'request_id':
                return 200, lookup_request(database, value).public()
        if target.path == '/pickup':
            if key == 'finished_id':
                return 200, pickup_finished(database, value).public()
            if key == 'shift':
                return 200, get_shift_manifest(database, value).public()
        if target.path in ('/release', '/sheet', '/pickup'):
            raise ValueError('unknown query argument for endpoint')
        raise NotFound('route_not_found', 'unknown endpoint')

    def _post(self, target) -> tuple[int, dict]:
        path = target.path
        if path in HINGE_POST_PATHS:
            return self._hinge_post(target)
        if path not in ('/release', '/proof', '/mount', '/front', '/back', '/finish'):
            raise NotFound('route_not_found', 'unknown endpoint')
        if target.query:
            raise ValueError('POST arguments belong in the JSON body')
        body = self._body()
        database = self.server.database
        order_id = _id(body, 'order_id')
        if path == '/release':
            order = release_order(
                database, order_id, _required(body, 'width'), _required(body, 'height'),
                _required(body, 'artwork'), _required(body, 'allowed_offsets'),
            )
            return 201, {'status': 'released', **order.public()}
        if path == '/proof':
            proof = request_proof(
                database, order_id, parse_direction(_required(body, 'direction')),
                _required(body, 'front_points'),
            )
            return 200, proof.public()
        sheet_id = _id(body, 'sheet_id')
        if path == '/mount':
            direction = parse_direction(_required(body, 'direction'))
            return 200, assign_and_mount(database, order_id, sheet_id, direction).public()
        if path == '/back' and is_hinge_sheet(database, sheet_id):
            raise Conflict('hinge_route_required', 'paired sheets must use /hinge-pairs/back')
        if path == '/finish':
            if is_hinge_sheet(database, sheet_id):
                raise Conflict('hinge_route_required', 'paired sheets must use /hinge-pairs/finish')
            finished = finish_sheet(database, order_id, sheet_id, self.server.shift)
            if finished is None:
                return 202, {
                    'status': 'pending', 'reason': 'faces_incomplete', 'finished_id': None,
                    'order_id': order_id, 'sheet_id': sheet_id,
                }
            return 200, finished.public()
        request_id = _id(body, 'request_id')
        if path == '/front':
            front = submit_front(database, order_id, sheet_id, request_id)
            return 200, {'status': 'impressed', 'impression': front.public()}
        back = submit_back(
            database, order_id, sheet_id, request_id, before_back_write=self.server.before_back_write,
        )
        return (202 if back.impression is None else 200), back.public()

    # ------------------------------------------------------------- hinge routes

    def _require_role(self, *roles: str) -> None:
        if self.server.role not in roles:
            raise NotFound('route_not_found', 'endpoint is not available for this station role')

    def _hinge_get(self, target, query) -> tuple[int, dict]:
        self._require_role(PRIMARY, SECONDARY)
        if len(query) != 1 or list(query.keys()) != ['pair_id'] or len(query['pair_id']) != 1:
            raise ValueError('exactly one pair_id query argument is required')
        pair_id = _identifier(query['pair_id'][0], 'pair_id')
        return 200, query_pair(self.server.database, pair_id)

    def _hinge_post(self, target) -> tuple[int, dict]:
        self._require_role(PRIMARY, SECONDARY)
        if target.query:
            raise ValueError('POST arguments belong in the JSON body')
        body = self._body()
        database = self.server.database
        role = self.server.role
        path = target.path

        if path == '/hinge-pairs/register':
            self._require_role(SECONDARY)
            pair_id = _id(body, 'pair_id')
            policy = parse_policy(_required(body, 'policy'))
            width = _integer(body, 'width')
            height = _integer(body, 'height')
            reply = register_secondary(
                database, pair_id, policy, width, height,
                _required(body, 'a'), _required(body, 'b'),
                self.server.policy,
            )
            return 200, reply

        pair_id = _id(body, 'pair_id')
        request_id = _id(body, 'request_id') if path != '/hinge-pairs' else None

        if path == '/hinge-pairs':
            self._require_role(PRIMARY)
            policy = parse_policy(body.get('policy', self.server.policy))
            pair = register_primary(
                database, self._peer(), policy, pair_id,
                _required(body, 'a'), _required(body, 'b'),
            )
            return 200, {'pair_id': pair.pair_id, 'a': pair.a.public(), 'b': pair.b.public()}

        if path == '/hinge-pairs/claim':
            if role == PRIMARY:
                reply = claim_primary(database, self._peer(), pair_id, request_id)
            else:
                target_edge = body.get('target_edge')
                if target_edge is not None and target_edge not in ('left', 'right'):
                    raise ValueError('target_edge must be left or right')
                reply = claim_secondary(database, pair_id, request_id, self.server.policy, target_edge)
            return 200, reply

        if path == '/hinge-pairs/back':
            if role == PRIMARY:
                impression = press_primary_back(database, pair_id, request_id)
            else:
                impression = press_secondary_back(database, pair_id, request_id)
            return 200, {'status': 'impressed', 'impression': impression.public()}

        if path == '/hinge-pairs/finish':
            sheet_id = _id(body, 'sheet_id')
            record = finish_primary(
                database,
                self.server.peer,
                self.server.shift,
                pair_id,
                request_id,
                sheet_id,
                body.get('front_request_id'),
                body.get('back_request_id'),
            )
            return 200, record.public()

        raise NotFound('route_not_found', 'unknown endpoint')

    def _peer(self) -> PeerClient:
        if self.server.peer is None:
            raise Conflict('peer_required', 'this station has no peer URL configured')
        return self.server.peer


def create_server(
    database: DatabasePath,
    *,
    port: int = 0,
    shift: str = 'day',
    before_back_write: BackPreflight | None = None,
    role: str = SINGLE,
    peer_url: str | None = None,
    hinge_policy: str = 'before_a',
) -> WorkshopServer:
    shift = _identifier(shift, 'shift')
    if role not in ROLES:
        raise ValueError('role must be single, primary or secondary')
    policy = parse_policy(hinge_policy)
    peer = None if peer_url is None else PeerClient(peer_url)
    if role == PRIMARY and peer is None:
        raise ValueError('a primary station requires --peer-url')
    initialize_database(database)
    return WorkshopServer(database, port, shift, before_back_write, role, peer, policy)


def main() -> None:
    parser = argparse.ArgumentParser(description='Run the local tactile-card workshop service')
    parser.add_argument('--db', required=True, help='Path to the workshop SQLite database')
    parser.add_argument('--port', type=int, default=8080)
    parser.add_argument('--shift', default='day')
    parser.add_argument('--role', choices=ROLES, default=SINGLE)
    parser.add_argument('--peer-url', default=None)
    parser.add_argument('--hinge-policy', choices=('before_a', 'after_a'), default='before_a')
    args = parser.parse_args()
    with create_server(
        args.db, port=args.port, shift=args.shift, role=args.role,
        peer_url=args.peer_url, hinge_policy=args.hinge_policy,
    ) as server:
        print(f'http://127.0.0.1:{server.server_port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
