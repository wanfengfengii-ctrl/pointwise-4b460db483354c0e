"""Edge geometry for left/right hinge pairs.

A binding edge is the whole column at one side of the stock.  The edge is only
clear when neither face of the same sheet carries an impressed point in that
column.  Pair back placements reuse the original offset permits and collision
rules, optionally filtered by the edge they must keep clear.
"""

from collections.abc import Iterable, Iterator

from layout.grid import Grid, Point, translate_points
from layout.orientation import Direction, to_front_coordinates
from layout.placements import BackPlacementSpec, Placement, select_placement

LEFT = 'left'
RIGHT = 'right'
EDGES = (LEFT, RIGHT)


def edge_column(edge: str, grid: Grid) -> int:
    if edge == LEFT:
        return 0
    if edge == RIGHT:
        return grid.width - 1
    raise ValueError('edge must be left or right')


def opposite(edge: str) -> str:
    if edge == LEFT:
        return RIGHT
    if edge == RIGHT:
        return LEFT
    raise ValueError('edge must be left or right')


def _touches_column(points: Iterable[Point], column: int) -> bool:
    return any(x == column for x, _ in points)


def front_allows_edge(front_points: Iterable[Point], edge: str, grid: Grid) -> bool:
    return not _touches_column(front_points, edge_column(edge, grid))


def edge_is_clear(
    front_points: Iterable[Point], back_points: Iterable[Point], edge: str, grid: Grid
) -> bool:
    column = edge_column(edge, grid)
    return not _touches_column(front_points, column) and not _touches_column(back_points, column)


def clear_edges(
    front_points: Iterable[Point], back_points: Iterable[Point], grid: Grid
) -> frozenset[str]:
    front = tuple(front_points)
    back = tuple(back_points)
    return frozenset(
        edge for edge in EDGES if edge_is_clear(front, back, edge, grid)
    )


def choose_edge(clear: Iterable[str]) -> str | None:
    available = frozenset(clear)
    if RIGHT in available:
        return RIGHT
    if LEFT in available:
        return LEFT
    return None


def candidate_placements(
    spec: BackPlacementSpec, direction: Direction, front_points: Iterable[Point]
) -> Iterator[Placement]:
    """Yield the original, permit-ordered, collision-free placements."""
    occupied = set(front_points)
    for offset in spec.allowed_offsets:
        translated = translate_points(spec.points, offset)
        if any(not spec.grid.contains(point) for point in translated):
            continue
        projected = to_front_coordinates(translated, spec.grid, direction)
        if occupied.isdisjoint(projected):
            yield Placement(offset, projected)


def edge_placement(
    spec: BackPlacementSpec,
    direction: Direction,
    front_points: Iterable[Point],
    edge: str,
) -> Placement | None:
    """First permit-ordered placement whose back points avoid the edge column."""
    column = edge_column(edge, spec.grid)
    front = tuple(front_points)
    if _touches_column(front, column):
        return None
    for placement in candidate_placements(spec, direction, front):
        if not _touches_column(placement.points, column):
            return placement
    return None


def neutral_placement(
    spec: BackPlacementSpec, direction: Direction, front_points: Iterable[Point]
) -> Placement | None:
    """Placement keeping both side columns clear so either edge stays open."""
    grid = spec.grid
    front = tuple(front_points)
    if _touches_column(front, 0) or _touches_column(front, grid.width - 1):
        return None
    for placement in candidate_placements(spec, direction, front):
        points = placement.points
        if not _touches_column(points, 0) and not _touches_column(points, grid.width - 1):
            return placement
    return None


def standard_placement(
    spec: BackPlacementSpec, direction: Direction, front_points: Iterable[Point]
) -> Placement | None:
    return select_placement(spec, direction, front_points)
