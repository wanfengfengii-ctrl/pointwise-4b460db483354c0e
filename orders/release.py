from layout.placements import normalize_offsets
from orders.artwork import FrozenOrder, parse_artwork
from orders.catalog import insert_released_order
from orders.stock import parse_stock
from production.storage import DatabasePath, write_transaction


def release_order(
    database: DatabasePath,
    order_id: str,
    width: object,
    height: object,
    artwork: object,
    allowed_offsets: object,
) -> FrozenOrder:
    stock = parse_stock(width, height)
    order = FrozenOrder(
        order_id=order_id,
        stock=stock,
        artwork=parse_artwork(artwork, stock),
        allowed_offsets=normalize_offsets(allowed_offsets),
    )
    with write_transaction(database) as connection:
        insert_released_order(connection, order)
    return order
