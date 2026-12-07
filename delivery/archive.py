import json
import sqlite3
from dataclasses import dataclass

from press.impressions import Impression


@dataclass(frozen=True)
class FinishedRecord:
    finished_id: str
    order_id: str
    sheet_id: str
    shift: str
    front: Impression
    back: Impression

    def summary(self) -> dict:
        return {'finished_id': self.finished_id, 'order_id': self.order_id, 'sheet_id': self.sheet_id}

    def public(self) -> dict:
        return {
            **self.summary(),
            'status': 'finished',
            'shift': self.shift,
            'front': self.front.public(),
            'back': self.back.public(),
        }


def initialize_archive(connection: sqlite3.Connection) -> None:
    connection.execute('''
        CREATE TABLE IF NOT EXISTS finished (
            finish_sequence INTEGER PRIMARY KEY,
            finished_id TEXT NOT NULL UNIQUE,
            order_id TEXT NOT NULL,
            sheet_id TEXT NOT NULL UNIQUE,
            shift TEXT NOT NULL,
            front_snapshot TEXT NOT NULL,
            back_snapshot TEXT NOT NULL,
            FOREIGN KEY (sheet_id, order_id) REFERENCES sheets (sheet_id, order_id)
        )
    ''')
    connection.execute('''
        CREATE INDEX IF NOT EXISTS finished_by_shift ON finished (shift, finish_sequence)
    ''')


def store_finished(
    connection: sqlite3.Connection,
    order_id: str,
    sheet_id: str,
    shift: str,
    front: Impression,
    back: Impression,
) -> FinishedRecord:
    finished = FinishedRecord(f'F-{sheet_id}', order_id, sheet_id, shift, front, back)
    connection.execute('''
        INSERT INTO finished (finished_id, order_id, sheet_id, shift, front_snapshot, back_snapshot)
        VALUES (?, ?, ?, ?, ?, ?)
    ''', (
        finished.finished_id, order_id, sheet_id, shift,
        json.dumps(front.public()), json.dumps(back.public()),
    ))
    return finished


def _read_finished(row: sqlite3.Row) -> FinishedRecord:
    return FinishedRecord(
        finished_id=row['finished_id'],
        order_id=row['order_id'],
        sheet_id=row['sheet_id'],
        shift=row['shift'],
        front=Impression.from_public(json.loads(row['front_snapshot'])),
        back=Impression.from_public(json.loads(row['back_snapshot'])),
    )


def get_finished(connection: sqlite3.Connection, finished_id: str) -> FinishedRecord | None:
    row = connection.execute(
        'SELECT * FROM finished WHERE finished_id = ?', (finished_id,)
    ).fetchone()
    return None if row is None else _read_finished(row)


def find_finished_by_sheet(connection: sqlite3.Connection, sheet_id: str) -> FinishedRecord | None:
    row = connection.execute('SELECT * FROM finished WHERE sheet_id = ?', (sheet_id,)).fetchone()
    return None if row is None else _read_finished(row)


def list_finished_by_shift(
    connection: sqlite3.Connection, shift: str
) -> tuple[FinishedRecord, ...]:
    rows = connection.execute('SELECT * FROM finished WHERE shift = ? ORDER BY finish_sequence', (shift,))
    return tuple(_read_finished(row) for row in rows)
