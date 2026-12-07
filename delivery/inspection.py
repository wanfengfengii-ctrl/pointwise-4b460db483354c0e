import sqlite3
from dataclasses import dataclass

from press.impressions import Impression
from press.sheets import require_sheet


@dataclass(frozen=True)
class Inspection:
    order_id: str
    sheet_id: str
    front: Impression | None
    back: Impression | None


def inspect_sheet(connection: sqlite3.Connection, order_id: str, sheet_id: str) -> Inspection:
    sheet = require_sheet(connection, sheet_id, order_id)
    front = sheet.first('front')
    back = sheet.first('back')
    for impression in (front, back):
        if impression is not None and (impression.order_id, impression.sheet_id) != (order_id, sheet_id):
            raise RuntimeError('impression does not belong to the inspected sheet')
    return Inspection(order_id, sheet_id, front, back)
