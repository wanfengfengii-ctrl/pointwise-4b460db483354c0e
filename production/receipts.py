import sqlite3
from dataclasses import dataclass

from press.impressions import Impression, get_impression
from production.storage import Conflict


@dataclass(frozen=True)
class RequestIdentity:
    request_id: str
    order_id: str
    sheet_id: str
    face: str


@dataclass(frozen=True)
class Receipt:
    identity: RequestIdentity
    impression: Impression | None

    def public(self) -> dict:
        return {
            'request_id': self.identity.request_id,
            'order_id': self.identity.order_id,
            'sheet_id': self.identity.sheet_id,
            'face': self.identity.face,
            'status': 'pending' if self.impression is None else 'impressed',
            'impression': None if self.impression is None else self.impression.public(),
        }


def initialize_receipts(connection: sqlite3.Connection) -> None:
    connection.execute('''
        CREATE TABLE IF NOT EXISTS requests (
            request_id TEXT PRIMARY KEY NOT NULL,
            order_id TEXT NOT NULL,
            sheet_id TEXT NOT NULL,
            face TEXT NOT NULL CHECK (face IN ('front', 'back')),
            impression_id INTEGER,
            FOREIGN KEY (sheet_id, order_id) REFERENCES sheets (sheet_id, order_id),
            FOREIGN KEY (impression_id, order_id, sheet_id, face)
                REFERENCES impressions (impression_id, order_id, sheet_id, face)
        )
    ''')


def get_receipt(connection: sqlite3.Connection, request_id: str) -> Receipt | None:
    row = connection.execute(
        'SELECT * FROM requests WHERE request_id = ?', (request_id,)
    ).fetchone()
    if row is None:
        return None
    identity = RequestIdentity(row['request_id'], row['order_id'], row['sheet_id'], row['face'])
    impression_id = row['impression_id']
    impression = None if impression_id is None else get_impression(connection, impression_id)
    return Receipt(identity, impression)


def check_request(connection: sqlite3.Connection, identity: RequestIdentity) -> Receipt | None:
    receipt = get_receipt(connection, identity.request_id)
    if receipt is not None and receipt.identity != identity:
        raise Conflict('request_identity_mismatch', 'request number is bound to different parameters')
    return receipt


def bind_request(connection: sqlite3.Connection, identity: RequestIdentity) -> Receipt:
    receipt = check_request(connection, identity)
    if receipt is not None:
        return receipt
    connection.execute('''
        INSERT INTO requests (request_id, order_id, sheet_id, face) VALUES (?, ?, ?, ?)
    ''', (identity.request_id, identity.order_id, identity.sheet_id, identity.face))
    return Receipt(identity, None)


def bind_first_result(
    connection: sqlite3.Connection, identity: RequestIdentity, impression: Impression
) -> Receipt:
    updated = connection.execute('''
        UPDATE requests SET impression_id = ?
        WHERE request_id = ? AND order_id = ? AND sheet_id = ? AND face = ?
            AND impression_id IS NULL
    ''', (
        impression.impression_id, identity.request_id,
        identity.order_id, identity.sheet_id, identity.face,
    ))
    if updated.rowcount == 0:
        previous = check_request(connection, identity)
        if previous is None or previous.impression != impression:
            raise RuntimeError('first result cannot be bound to this request')
        return previous
    return Receipt(identity, impression)
