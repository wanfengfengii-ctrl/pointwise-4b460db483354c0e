import json
import sqlite3
from dataclasses import dataclass

from layout.grid import Point, points_json
from layout.orientation import Direction


@dataclass(frozen=True)
class Impression:
    impression_id: int
    order_id: str
    sheet_id: str
    face: str
    direction: Direction
    position: Point
    points: tuple[Point, ...]
    request_id: str

    def public(self) -> dict:
        return {
            'impression_id': self.impression_id,
            'order_id': self.order_id,
            'sheet_id': self.sheet_id,
            'face': self.face,
            'direction': self.direction.value,
            'position': list(self.position),
            'points': points_json(self.points),
            'request_id': self.request_id,
        }

    @classmethod
    def from_public(cls, data: dict) -> 'Impression':
        return cls(
            impression_id=data['impression_id'],
            order_id=data['order_id'],
            sheet_id=data['sheet_id'],
            face=data['face'],
            direction=Direction(data['direction']),
            position=tuple(data['position']),
            points=tuple(tuple(point) for point in data['points']),
            request_id=data['request_id'],
        )


def initialize_impressions(connection: sqlite3.Connection) -> None:
    connection.execute('''
        CREATE TABLE IF NOT EXISTS impressions (
            impression_id INTEGER PRIMARY KEY,
            order_id TEXT NOT NULL,
            sheet_id TEXT NOT NULL,
            face TEXT NOT NULL CHECK (face IN ('front', 'back')),
            direction TEXT NOT NULL CHECK (direction IN ('same', 'reverse')),
            position TEXT NOT NULL,
            points TEXT NOT NULL,
            request_id TEXT NOT NULL UNIQUE,
            UNIQUE (sheet_id, face),
            UNIQUE (impression_id, order_id, sheet_id, face),
            FOREIGN KEY (sheet_id, order_id) REFERENCES sheets (sheet_id, order_id)
        )
    ''')


def _stored_impression(row: sqlite3.Row) -> Impression:
    data = dict(row)
    data['position'] = json.loads(data['position'])
    data['points'] = json.loads(data['points'])
    return Impression.from_public(data)


def record_impression(
    connection: sqlite3.Connection,
    *,
    order_id: str,
    sheet_id: str,
    face: str,
    direction: Direction,
    position: Point,
    points: tuple[Point, ...],
    request_id: str,
) -> Impression:
    connection.execute('''
        INSERT INTO impressions (order_id, sheet_id, face, direction, position, points, request_id)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    ''', (order_id, sheet_id, face, direction.value, json.dumps(position), json.dumps(points), request_id))
    first = get_first_impression(connection, sheet_id, face)
    if first is None:
        raise RuntimeError('saved impression could not be read back')
    return first


def get_first_impression(
    connection: sqlite3.Connection, sheet_id: str, face: str
) -> Impression | None:
    row = connection.execute(
        'SELECT * FROM impressions WHERE sheet_id = ? AND face = ?', (sheet_id, face)
    ).fetchone()
    return None if row is None else _stored_impression(row)


def get_impression(connection: sqlite3.Connection, impression_id: int) -> Impression:
    row = connection.execute(
        'SELECT * FROM impressions WHERE impression_id = ?', (impression_id,)
    ).fetchone()
    if row is None:
        raise RuntimeError('receipt points to a missing impression')
    return _stored_impression(row)


def list_sheet_impressions(
    connection: sqlite3.Connection, sheet_id: str
) -> tuple[Impression, ...]:
    rows = connection.execute(
        'SELECT * FROM impressions WHERE sheet_id = ? ORDER BY impression_id', (sheet_id,)
    )
    return tuple(_stored_impression(row) for row in rows)
