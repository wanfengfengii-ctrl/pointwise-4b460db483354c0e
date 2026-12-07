import json
import sqlite3

from layout.placements import normalize_offsets
from orders.artwork import FrozenOrder, parse_artwork
from orders.stock import parse_stock
from production.storage import Conflict, NotFound


def initialize_catalog(connection: sqlite3.Connection) -> None:
    connection.execute('''
        CREATE TABLE IF NOT EXISTS released_orders (
            order_id TEXT PRIMARY KEY NOT NULL,
            stock TEXT NOT NULL,
            artwork TEXT NOT NULL,
            allowed_offsets TEXT NOT NULL
        )
    ''')


def get_order(connection: sqlite3.Connection, order_id: str) -> FrozenOrder:
    row = connection.execute(
        'SELECT * FROM released_orders WHERE order_id = ?', (order_id,)
    ).fetchone()
    if row is None:
        raise NotFound('order_not_found', 'released order does not exist')
    dimensions = json.loads(row['stock'])
    stock = parse_stock(dimensions['width'], dimensions['height'])
    return FrozenOrder(
        order_id=row['order_id'],
        stock=stock,
        artwork=parse_artwork(json.loads(row['artwork']), stock),
        allowed_offsets=normalize_offsets(json.loads(row['allowed_offsets'])),
    )


def insert_released_order(connection: sqlite3.Connection, order: FrozenOrder) -> None:
    result = connection.execute('''
        INSERT INTO released_orders (order_id, stock, artwork, allowed_offsets)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(order_id) DO NOTHING
    ''', (
        order.order_id,
        json.dumps(order.stock.public()),
        json.dumps(order.artwork.public()),
        json.dumps(order.allowed_offsets),
    ))
    if result.rowcount == 0:
        raise Conflict('order_already_released', 'the order is already frozen')
