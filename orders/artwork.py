from dataclasses import dataclass

from layout.grid import Point, normalize_points, points_json
from orders.stock import StockSpec


@dataclass(frozen=True)
class Artwork:
    front: tuple[Point, ...]
    back: tuple[Point, ...]

    def public(self) -> dict:
        return {'front': points_json(self.front), 'back': points_json(self.back)}


@dataclass(frozen=True)
class FrozenOrder:
    order_id: str
    stock: StockSpec
    artwork: Artwork
    allowed_offsets: tuple[Point, ...]

    def public(self) -> dict:
        return {
            'order_id': self.order_id,
            **self.stock.public(),
            'artwork': self.artwork.public(),
            'allowed_offsets': points_json(self.allowed_offsets),
        }


def parse_artwork(raw: object, stock: StockSpec) -> Artwork:
    if not isinstance(raw, dict) or 'front' not in raw or 'back' not in raw:
        raise ValueError('artwork must contain front and back point arrays')
    grid = stock.grid
    return Artwork(
        front=normalize_points(raw['front'], grid, 'front artwork'),
        back=normalize_points(raw['back'], grid, 'back artwork'),
    )
