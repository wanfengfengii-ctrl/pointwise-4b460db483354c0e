import sqlite3
from dataclasses import dataclass

from production.storage import Conflict


@dataclass(frozen=True)
class Assignment:
    order_id: str
    sheet_id: str


def initialize_assignments(connection: sqlite3.Connection) -> None:
    connection.execute('''
        CREATE TABLE IF NOT EXISTS assignments (
            sheet_id TEXT PRIMARY KEY NOT NULL,
            order_id TEXT NOT NULL REFERENCES released_orders(order_id),
            UNIQUE (sheet_id, order_id)
        )
    ''')


def get_assignment(connection: sqlite3.Connection, sheet_id: str) -> Assignment | None:
    row = connection.execute(
        'SELECT order_id, sheet_id FROM assignments WHERE sheet_id = ?', (sheet_id,)
    ).fetchone()
    if row is None:
        return None
    return Assignment(row['order_id'], row['sheet_id'])


def claim_sheet(connection: sqlite3.Connection, order_id: str, sheet_id: str) -> Assignment:
    assignment = get_assignment(connection, sheet_id)
    if assignment is not None:
        if assignment.order_id != order_id:
            raise Conflict('sheet_order_mismatch', 'sheet is assigned to a different order')
        return assignment
    connection.execute(
        'INSERT INTO assignments (sheet_id, order_id) VALUES (?, ?)', (sheet_id, order_id)
    )
    return Assignment(order_id, sheet_id)
