import sqlite3
from dataclasses import dataclass

from layout.orientation import Direction
from press.impressions import Impression, list_sheet_impressions
from production.storage import Conflict, NotFound


@dataclass(frozen=True)
class Sheet:
    sheet_id: str
    order_id: str
    direction: Direction
    impressions: tuple[Impression, ...]

    def first(self, face: str) -> Impression | None:
        return next((item for item in self.impressions if item.face == face), None)

    def public(self) -> dict:
        return {
            'sheet_id': self.sheet_id,
            'order_id': self.order_id,
            'direction': self.direction.value,
            'impressions': [item.public() for item in self.impressions],
        }


def initialize_sheets(connection: sqlite3.Connection) -> None:
    connection.execute('''
        CREATE TABLE IF NOT EXISTS sheets (
            sheet_id TEXT PRIMARY KEY NOT NULL,
            order_id TEXT NOT NULL,
            direction TEXT NOT NULL CHECK (direction IN ('same', 'reverse')),
            UNIQUE (sheet_id, order_id),
            FOREIGN KEY (sheet_id, order_id) REFERENCES assignments (sheet_id, order_id)
        )
    ''')


def get_sheet(connection: sqlite3.Connection, sheet_id: str) -> Sheet | None:
    row = connection.execute(
        'SELECT sheet_id, order_id, direction FROM sheets WHERE sheet_id = ?', (sheet_id,)
    ).fetchone()
    if row is None:
        return None
    return Sheet(
        sheet_id=row['sheet_id'],
        order_id=row['order_id'],
        direction=Direction(row['direction']),
        impressions=list_sheet_impressions(connection, sheet_id),
    )


def require_sheet(connection: sqlite3.Connection, sheet_id: str, order_id: str) -> Sheet:
    sheet = get_sheet(connection, sheet_id)
    if sheet is None:
        raise NotFound('sheet_not_found', 'sheet is not mounted')
    if sheet.order_id != order_id:
        raise Conflict('sheet_order_mismatch', 'sheet belongs to a different order')
    return sheet


def set_mount(
    connection: sqlite3.Connection, sheet_id: str, order_id: str, direction: Direction
) -> Sheet:
    result = connection.execute('''
        INSERT INTO sheets (sheet_id, order_id, direction) VALUES (?, ?, ?)
        ON CONFLICT(sheet_id) DO UPDATE SET direction = excluded.direction
        WHERE sheets.order_id = excluded.order_id
    ''', (sheet_id, order_id, direction.value))
    if result.rowcount == 0:
        raise Conflict('sheet_order_mismatch', 'sheet belongs to a different order')
    return require_sheet(connection, sheet_id, order_id)
