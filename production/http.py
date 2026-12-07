import argparse
import json
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from delivery.archive import initialize_archive
from delivery.finish import finish_sheet
from delivery.pickup import pickup_finished
from delivery.shift import get_shift_manifest
from layout.orientation import parse_direction
from orders.catalog import get_order, initialize_catalog
from orders.release import release_order
from press.impressions import initialize_impressions
from press.sheets import initialize_sheets
from production.assignment import initialize_assignments
from production.dispatch import BackPreflight, assign_and_mount, request_proof, submit_back, submit_front
from production.progress import get_progress, lookup_request
from production.receipts import initialize_receipts
from production.storage import DatabasePath, NotFound, WorkshopError, read_transaction, write_transaction


def initialize_database(database: DatabasePath) -> None:
    with write_transaction(database) as connection:
        initialize_catalog(connection)
        initialize_assignments(connection)
        initialize_sheets(connection)
        initialize_impressions(connection)
        initialize_receipts(connection)
        initialize_archive(connection)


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


def _reject_constant(value: str):
    raise ValueError(f'{value} is not a JSON number')


class WorkshopServer(ThreadingHTTPServer):
    def __init__(
        self,
        database: DatabasePath,
        port: int,
        shift: str,
        before_back_write: BackPreflight | None,
    ):
        self.database = database
        self.shift = shift
        self.before_back_write = before_back_write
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
        if path == '/finish':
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


def create_server(
    database: DatabasePath,
    *,
    port: int = 0,
    shift: str = 'day',
    before_back_write: BackPreflight | None = None,
) -> WorkshopServer:
    shift = _identifier(shift, 'shift')
    initialize_database(database)
    return WorkshopServer(database, port, shift, before_back_write)


def main() -> None:
    parser = argparse.ArgumentParser(description='Run the local tactile-card workshop service')
    parser.add_argument('--db', required=True, help='Path to the workshop SQLite database')
    parser.add_argument('--port', type=int, default=8080)
    parser.add_argument('--shift', default='day')
    args = parser.parse_args()
    with create_server(args.db, port=args.port, shift=args.shift) as server:
        print(f'http://127.0.0.1:{server.server_port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
