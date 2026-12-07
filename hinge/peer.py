"""JSON HTTP client used between the primary and secondary stations."""

import json
from http.client import HTTPConnection
from urllib.parse import urlsplit

from production.storage import Conflict, NotFound, WorkshopError


class PeerPending(WorkshopError):
    status = 202

    def __init__(self, code: str, message: str, payload: dict):
        super().__init__(code, message)
        self.payload = payload


class PeerUnavailable(WorkshopError):
    status = 202

    def __init__(self, message: str):
        super().__init__('peer_unavailable', message)


class PeerResponse:
    def __init__(self, status: int, payload: dict):
        self.status = status
        self.payload = payload


class PeerClient:
    def __init__(self, peer_url: str):
        parts = urlsplit(peer_url)
        if parts.scheme != 'http' or not parts.hostname:
            raise ValueError('peer-url must be an http URL')
        self.host = parts.hostname
        self.port = parts.port or 80
        self.path_root = parts.path.rstrip('/')

    def post(self, route: str, payload: dict) -> PeerResponse:
        body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        connection = HTTPConnection(self.host, self.port, timeout=5)
        try:
            try:
                connection.request(
                    'POST', self.path_root + route, body=body,
                    headers={'Content-Type': 'application/json; charset=utf-8'},
                )
                response = connection.getresponse()
                raw = response.read()
            except (OSError, ConnectionError) as exc:
                raise PeerUnavailable(f'peer station could not be reached: {exc}') from None
            try:
                decoded = json.loads(raw.decode('utf-8'))
            except (ValueError, UnicodeDecodeError):
                raise PeerUnavailable('peer station returned an unreadable response') from None
            if not isinstance(decoded, dict):
                raise PeerUnavailable('peer station returned a malformed response')
            return PeerResponse(response.status, decoded)
        finally:
            connection.close()

    def get(self, route: str, query: dict[str, str]) -> PeerResponse:
        from urllib.parse import urlencode

        connection = HTTPConnection(self.host, self.port, timeout=5)
        try:
            try:
                connection.request(
                    'GET', self.path_root + route + '?' + urlencode(query),
                )
                response = connection.getresponse()
                raw = response.read()
            except (OSError, ConnectionError):
                raise PeerUnavailable('peer station could not be reached') from None
            try:
                decoded = json.loads(raw.decode('utf-8'))
            except (ValueError, UnicodeDecodeError):
                raise PeerUnavailable('peer station returned an unreadable response') from None
            if not isinstance(decoded, dict):
                raise PeerUnavailable('peer station returned a malformed response')
            return PeerResponse(response.status, decoded)
        finally:
            connection.close()


def require_success(response: PeerResponse) -> dict:
    """Map a peer reply onto local workshop errors."""
    if response.status == 200 or response.status == 201:
        return response.payload
    error = response.payload.get('error', 'peer_rejected')
    message = response.payload.get('message', 'peer station rejected the request')
    if response.status == 202:
        raise PeerPending(error, message, response.payload)
    if response.status == 404:
        raise NotFound(error, message)
    if response.status == 409:
        raise Conflict(error, message)
    if response.status == 400:
        from production.storage import WorkshopError as _Error

        class _BadRequest(_Error):
            status = 400

        raise _BadRequest(error, message)
    raise PeerUnavailable(f'peer station replied with HTTP {response.status}')
