import sqlite3

from orders.artwork import FrozenOrder
from press.impressions import Impression, record_impression
from press.sheets import require_sheet


def impress_front(
    connection: sqlite3.Connection, order: FrozenOrder, sheet_id: str, request_id: str
) -> Impression:
    sheet = require_sheet(connection, sheet_id, order.order_id)
    first = sheet.first('front')
    if first is not None:
        return first
    return record_impression(
        connection,
        order_id=sheet.order_id,
        sheet_id=sheet.sheet_id,
        face='front',
        direction=sheet.direction,
        position=(0, 0),
        points=order.artwork.front,
        request_id=request_id,
    )
