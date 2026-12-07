from dataclasses import dataclass

from layout.grid import Grid


@dataclass(frozen=True)
class StockSpec:
    width: int
    height: int

    @property
    def grid(self) -> Grid:
        return Grid(self.width, self.height)

    def public(self) -> dict:
        return {'width': self.width, 'height': self.height}


def parse_stock(width: object, height: object) -> StockSpec:
    if type(width) is not int or type(height) is not int:
        raise ValueError('width and height must be integers')
    if width < 1 or height < 1:
        raise ValueError('width and height must be positive')
    return StockSpec(width, height)
