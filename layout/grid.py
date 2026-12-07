from collections.abc import Iterable
from dataclasses import dataclass


Point = tuple[int, int]


@dataclass(frozen=True)
class Grid:
    width: int
    height: int

    def contains(self, point: Point) -> bool:
        x, y = point
        return 0 <= x < self.width and 0 <= y < self.height


def parse_point(raw: object, label: str) -> Point:
    if not isinstance(raw, (list, tuple)) or len(raw) != 2:
        raise ValueError(f'{label} must be an integer pair')
    x, y = raw
    if type(x) is not int or type(y) is not int:
        raise ValueError(f'{label} must be an integer pair')
    return x, y


def normalize_points(raw: object, grid: Grid, label: str = 'points') -> tuple[Point, ...]:
    if not isinstance(raw, (list, tuple)):
        raise ValueError(f'{label} must be a point array')
    points = set()
    for index, item in enumerate(raw):
        point = parse_point(item, f'{label}[{index}]')
        if not grid.contains(point):
            raise ValueError(f'{label}[{index}] is outside the stock grid')
        points.add(point)
    return tuple(sorted(points))


def translate_points(points: Iterable[Point], offset: Point) -> tuple[Point, ...]:
    dx, dy = offset
    return tuple((x + dx, y + dy) for x, y in points)


def points_json(points: Iterable[Point]) -> list[list[int]]:
    return [list(point) for point in points]
