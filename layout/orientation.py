from collections.abc import Iterable
from enum import StrEnum

from layout.grid import Grid, Point


class Direction(StrEnum):
    SAME = 'same'
    REVERSE = 'reverse'


def parse_direction(raw: object) -> Direction:
    if not isinstance(raw, str):
        raise ValueError('direction must be same or reverse')
    try:
        return Direction(raw)
    except ValueError:
        raise ValueError('direction must be same or reverse') from None


def to_front_coordinates(
    points: Iterable[Point], grid: Grid, direction: Direction
) -> tuple[Point, ...]:
    if direction == Direction.REVERSE:
        return tuple(sorted((grid.width - 1 - x, y) for x, y in points))
    return tuple(sorted(points))
