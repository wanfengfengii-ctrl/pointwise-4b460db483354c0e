import sqlite3

from layout.orientation import Direction
from press.sheets import Sheet, set_mount
from production.assignment import get_assignment
from production.storage import Conflict, NotFound


def mount_sheet(
    connection: sqlite3.Connection, order_id: str, sheet_id: str, direction: Direction
) -> Sheet:
    assignment = get_assignment(connection, sheet_id)
    if assignment is None:
        raise NotFound('assignment_not_found', 'sheet must be assigned before mounting')
    if assignment.order_id != order_id:
        raise Conflict('sheet_order_mismatch', 'sheet is assigned to a different order')
    return set_mount(connection, assignment.sheet_id, assignment.order_id, direction)
