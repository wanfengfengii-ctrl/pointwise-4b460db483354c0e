from dataclasses import dataclass

from layout.grid import normalize_points
from layout.orientation import Direction
from layout.placements import BackPlacementSpec, Placement, select_placement
from orders.artwork import FrozenOrder


@dataclass(frozen=True)
class Proof:
    order_id: str
    direction: Direction
    placement: Placement | None

    def public(self) -> dict:
        result = {'order_id': self.order_id, 'direction': self.direction.value}
        if self.placement is None:
            return {**result, 'status': 'no_placement', 'position': None, 'points': None}
        return {**result, 'status': 'suggested', **self.placement.public()}


def build_back_spec(order: FrozenOrder) -> BackPlacementSpec:
    return BackPlacementSpec(order.stock.grid, order.artwork.back, order.allowed_offsets)


def build_proof(order: FrozenOrder, direction: Direction, front_points: object) -> Proof:
    spec = build_back_spec(order)
    occupied = normalize_points(front_points, spec.grid, 'front_points')
    return Proof(order.order_id, direction, select_placement(spec, direction, occupied))
