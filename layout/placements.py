from collections.abc import Iterable
from dataclasses import dataclass

from layout.grid import Grid, Point, parse_point, points_json, translate_points
from layout.orientation import Direction, to_front_coordinates


@dataclass(frozen=True)
class BackPlacementSpec:
    grid: Grid
    points: tuple[Point, ...]
    allowed_offsets: tuple[Point, ...]


@dataclass(frozen=True)
class Placement:
    position: Point
    points: tuple[Point, ...]

    def public(self) -> dict:
        return {'position': list(self.position), 'points': points_json(self.points)}


def normalize_offsets(raw: object) -> tuple[Point, ...]:
    if not isinstance(raw, (list, tuple)):
        raise ValueError('allowed_offsets must be an ordered array')
    return tuple(
        parse_point(item, f'allowed_offsets[{index}]')
        for index, item in enumerate(raw)
    )


def select_placement(
    spec: BackPlacementSpec, direction: Direction, front_points: Iterable[Point]
) -> Placement | None:
    occupied = set(front_points)
    for offset in spec.allowed_offsets:
        translated = translate_points(spec.points, offset)
        if any(not spec.grid.contains(point) for point in translated):
            continue
        projected = to_front_coordinates(translated, spec.grid, direction)
        if occupied.isdisjoint(projected):
            return Placement(offset, projected)
    return None
