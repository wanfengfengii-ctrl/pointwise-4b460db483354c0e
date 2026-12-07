"""Pure feasibility checks for hinge pair claims.

Two station-wide policies exist:

* ``before_a``: the secondary takes the ticket before A has been back-pressed.
  A can still choose any registered direction, so every registered A direction
  must have a legal standard placement (the edge A will keep is still open) and
  every registered B direction must admit a *neutral* placement that keeps both
  side columns clear, so B can later cover either edge.
* ``after_a``: the ticket is only taken once A has actually been back-pressed and
  its edge is fixed.  B only needs a placement that keeps the opposite edge
  clear for every registered B direction.
"""

from dataclasses import dataclass

from hinge.edges import (
    edge_placement,
    neutral_placement,
    opposite,
    standard_placement,
)
from hinge.store import AFTER_A, BEFORE_A, HingePair
from layout.placements import BackPlacementSpec
from orders.artwork import Artwork, FrozenOrder
from orders.stock import StockSpec


def spec_from_snapshot(snapshot: dict, width: int, height: int) -> BackPlacementSpec:
    stock = StockSpec(width, height)
    artwork = Artwork(
        front=tuple(tuple(point) for point in snapshot['front']),
        back=tuple(tuple(point) for point in snapshot['back']),
    )
    order = FrozenOrder(
        order_id=snapshot.get('order_id', 'snapshot'),
        stock=stock,
        artwork=artwork,
        allowed_offsets=tuple(tuple(point) for point in snapshot['allowed_offsets']),
    )
    return BackPlacementSpec(order.stock.grid, order.artwork.back, order.allowed_offsets)


def back_spec_for_order(order: FrozenOrder) -> BackPlacementSpec:
    return BackPlacementSpec(order.stock.grid, order.artwork.back, order.allowed_offsets)


@dataclass(frozen=True)
class Feasibility:
    feasible: bool
    reason: str | None = None


def before_a_feasible(pair: HingePair, a_spec: BackPlacementSpec, a_front: tuple) -> Feasibility:
    for direction in pair.a.directions:
        if standard_placement(a_spec, direction, a_front) is None:
            return Feasibility(False, 'no_placement')
    b_spec = spec_from_snapshot(pair.b_spec, pair.width, pair.height)
    b_front = tuple(tuple(point) for point in pair.b_spec['front'])
    for direction in pair.b.directions:
        if neutral_placement(b_spec, direction, b_front) is None:
            return Feasibility(False, 'edge_uncovered')
    return Feasibility(True)


def after_a_feasible_for_edge(pair: HingePair, a_edge: str) -> Feasibility:
    b_spec = spec_from_snapshot(pair.b_spec, pair.width, pair.height)
    b_front = tuple(tuple(point) for point in pair.b_spec['front'])
    target = opposite(a_edge)
    for direction in pair.b.directions:
        if edge_placement(b_spec, direction, b_front, target) is None:
            return Feasibility(False, 'edge_uncovered')
    return Feasibility(True)


def evaluate_before_a(
    pair: HingePair, a_spec: BackPlacementSpec, a_front: tuple
) -> Feasibility:
    if pair.policy != BEFORE_A:
        raise RuntimeError('before_a evaluation requires the before_a policy')
    return before_a_feasible(pair, a_spec, a_front)


def evaluate_after_a(pair: HingePair, a_edge: str) -> Feasibility:
    if pair.policy != AFTER_A:
        raise RuntimeError('after_a evaluation requires the after_a policy')
    return after_a_feasible_for_edge(pair, a_edge)
