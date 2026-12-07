"""SQLite storage for hinge pair registrations, requests and signed records."""

import json
import sqlite3
from dataclasses import dataclass

from layout.orientation import Direction
from press.impressions import Impression
from production.storage import Conflict

BEFORE_A = 'before_a'
AFTER_A = 'after_a'
POLICIES = (BEFORE_A, AFTER_A)


@dataclass(frozen=True)
class SheetRef:
    order_id: str
    sheet_id: str
    directions: tuple[Direction, ...]

    def public(self) -> dict:
        return {
            'order_id': self.order_id,
            'sheet_id': self.sheet_id,
            'directions': [direction.value for direction in self.directions],
        }


@dataclass(frozen=True)
class HingePair:
    pair_id: str
    a: SheetRef
    b: SheetRef
    policy: str
    width: int
    height: int
    b_spec: dict
    claimed: bool
    b_target_edge: str | None

    def public(self) -> dict:
        return {
            'pair_id': self.pair_id,
            'a': self.a.public(),
            'b': self.b.public(),
            'policy': self.policy,
            'width': self.width,
            'height': self.height,
            'claimed': self.claimed,
            'b_target_edge': self.b_target_edge,
        }


@dataclass(frozen=True)
class HingeFinished:
    pair_id: str
    edge: str
    station: str
    shift: str
    finished_id: str
    order_id: str
    sheet_id: str
    front: Impression
    back: Impression

    def public(self) -> dict:
        return {
            'pair_id': self.pair_id,
            'edge': self.edge,
            'station': self.station,
            'finished_id': self.finished_id,
            'order_id': self.order_id,
            'sheet_id': self.sheet_id,
            'status': 'finished',
            'shift': self.shift,
            'front': self.front.public(),
            'back': self.back.public(),
        }

    def summary(self) -> dict:
        return {
            'finished_id': self.finished_id,
            'order_id': self.order_id,
            'sheet_id': self.sheet_id,
            'pair_id': self.pair_id,
            'edge': self.edge,
            'station': self.station,
        }


def initialize_hinge(connection: sqlite3.Connection) -> None:
    connection.execute('''
        CREATE TABLE IF NOT EXISTS hinge_pairs (
            pair_id TEXT PRIMARY KEY NOT NULL,
            a_order_id TEXT NOT NULL,
            a_sheet_id TEXT NOT NULL,
            a_directions TEXT NOT NULL,
            b_order_id TEXT NOT NULL,
            b_sheet_id TEXT NOT NULL,
            b_directions TEXT NOT NULL,
            policy TEXT NOT NULL CHECK (policy IN ('before_a', 'after_a')),
            width INTEGER NOT NULL,
            height INTEGER NOT NULL,
            b_spec TEXT NOT NULL,
            claimed INTEGER NOT NULL DEFAULT 0,
            b_target_edge TEXT,
            UNIQUE (a_sheet_id),
            UNIQUE (b_sheet_id)
        )
    ''')
    connection.execute('''
        CREATE TABLE IF NOT EXISTS hinge_finished (
            finish_sequence INTEGER PRIMARY KEY,
            pair_id TEXT NOT NULL,
            edge TEXT NOT NULL CHECK (edge IN ('left', 'right')),
            station TEXT NOT NULL CHECK (station IN ('primary', 'secondary')),
            shift TEXT NOT NULL,
            finished_id TEXT NOT NULL UNIQUE,
            order_id TEXT NOT NULL,
            sheet_id TEXT NOT NULL,
            front_snapshot TEXT NOT NULL,
            back_snapshot TEXT NOT NULL,
            UNIQUE (pair_id, station)
        )
    ''')
    connection.execute('''
        CREATE TABLE IF NOT EXISTS hinge_requests (
            request_id TEXT PRIMARY KEY NOT NULL,
            pair_id TEXT NOT NULL,
            kind TEXT NOT NULL CHECK (kind IN ('claim', 'finish'))
        )
    ''')


def _ref(row: sqlite3.Row, prefix: str) -> SheetRef:
    return SheetRef(
        order_id=row[f'{prefix}_order_id'],
        sheet_id=row[f'{prefix}_sheet_id'],
        directions=tuple(Direction(value) for value in json.loads(row[f'{prefix}_directions'])),
    )


def _pair(row: sqlite3.Row) -> HingePair:
    target = row['b_target_edge']
    return HingePair(
        pair_id=row['pair_id'],
        a=_ref(row, 'a'),
        b=_ref(row, 'b'),
        policy=row['policy'],
        width=row['width'],
        height=row['height'],
        b_spec=json.loads(row['b_spec']),
        claimed=bool(row['claimed']),
        b_target_edge=None if target is None else target,
    )


def insert_pair(
    connection: sqlite3.Connection,
    *,
    pair_id: str,
    a: SheetRef,
    b: SheetRef,
    policy: str,
    width: int,
    height: int,
    b_spec: dict,
) -> None:
    connection.execute('''
        INSERT INTO hinge_pairs (
            pair_id, a_order_id, a_sheet_id, a_directions,
            b_order_id, b_sheet_id, b_directions,
            policy, width, height, b_spec
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ''', (
        pair_id,
        a.order_id, a.sheet_id, json.dumps([d.value for d in a.directions]),
        b.order_id, b.sheet_id, json.dumps([d.value for d in b.directions]),
        policy, width, height, json.dumps(b_spec, ensure_ascii=False),
    ))


def get_pair(connection: sqlite3.Connection, pair_id: str) -> HingePair | None:
    row = connection.execute(
        'SELECT * FROM hinge_pairs WHERE pair_id = ?', (pair_id,)
    ).fetchone()
    return None if row is None else _pair(row)


def find_pair_for_sheet(connection: sqlite3.Connection, sheet_id: str) -> HingePair | None:
    row = connection.execute(
        'SELECT * FROM hinge_pairs WHERE a_sheet_id = ? OR b_sheet_id = ?',
        (sheet_id, sheet_id),
    ).fetchone()
    return None if row is None else _pair(row)


def mark_claimed(connection: sqlite3.Connection, pair_id: str, b_target_edge: str | None) -> None:
    result = connection.execute('''
        UPDATE hinge_pairs SET claimed = 1, b_target_edge = ?
        WHERE pair_id = ? AND claimed = 0
    ''', (b_target_edge, pair_id))
    if result.rowcount == 0:
        pair = get_pair(connection, pair_id)
        if pair is None or not pair.claimed:
            raise RuntimeError('claim could not be saved')


def remember_request(
    connection: sqlite3.Connection, request_id: str, pair_id: str, kind: str
) -> None:
    existing = connection.execute(
        'SELECT pair_id, kind FROM hinge_requests WHERE request_id = ?', (request_id,)
    ).fetchone()
    if existing is not None:
        if (existing['pair_id'], existing['kind']) != (pair_id, kind):
            raise Conflict(
                'request_identity_mismatch', 'request number is bound to different parameters'
            )
        return
    connection.execute(
        'INSERT INTO hinge_requests (request_id, pair_id, kind) VALUES (?, ?, ?)',
        (request_id, pair_id, kind),
    )


def get_request(connection: sqlite3.Connection, request_id: str) -> tuple[str, str] | None:
    row = connection.execute(
        'SELECT pair_id, kind FROM hinge_requests WHERE request_id = ?', (request_id,)
    ).fetchone()
    return None if row is None else (row['pair_id'], row['kind'])


def insert_finished(
    connection: sqlite3.Connection, record: HingeFinished
) -> None:
    connection.execute('''
        INSERT INTO hinge_finished (
            pair_id, edge, station, shift, finished_id, order_id, sheet_id,
            front_snapshot, back_snapshot
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    ''', (
        record.pair_id, record.edge, record.station, record.shift,
        record.finished_id, record.order_id, record.sheet_id,
        json.dumps(record.front.public()), json.dumps(record.back.public()),
    ))


def get_finished(connection: sqlite3.Connection, finished_id: str) -> HingeFinished | None:
    row = connection.execute(
        'SELECT * FROM hinge_finished WHERE finished_id = ?', (finished_id,)
    ).fetchone()
    return None if row is None else _finished(row)


def list_pair_finished(connection: sqlite3.Connection, pair_id: str) -> tuple[HingeFinished, ...]:
    rows = connection.execute(
        'SELECT * FROM hinge_finished WHERE pair_id = ? ORDER BY finish_sequence', (pair_id,)
    )
    return tuple(_finished(row) for row in rows)


def get_station_finished(
    connection: sqlite3.Connection, pair_id: str, station: str
) -> HingeFinished | None:
    row = connection.execute(
        'SELECT * FROM hinge_finished WHERE pair_id = ? AND station = ?', (pair_id, station)
    ).fetchone()
    return None if row is None else _finished(row)


def list_finished_by_shift(
    connection: sqlite3.Connection, shift: str
) -> tuple[HingeFinished, ...]:
    rows = connection.execute(
        'SELECT * FROM hinge_finished WHERE shift = ? ORDER BY finish_sequence', (shift,)
    )
    return tuple(_finished(row) for row in rows)


def _finished(row: sqlite3.Row) -> HingeFinished:
    return HingeFinished(
        pair_id=row['pair_id'],
        edge=row['edge'],
        station=row['station'],
        shift=row['shift'],
        finished_id=row['finished_id'],
        order_id=row['order_id'],
        sheet_id=row['sheet_id'],
        front=Impression.from_public(json.loads(row['front_snapshot'])),
        back=Impression.from_public(json.loads(row['back_snapshot'])),
    )
