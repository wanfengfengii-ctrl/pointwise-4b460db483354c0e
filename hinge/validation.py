"""Parsing and local validation of hinge pair requests."""

from layout.orientation import Direction, parse_direction
from orders.catalog import get_order
from press.impressions import get_first_impression
from press.sheets import get_sheet
from production.storage import Conflict, NotFound
from hinge.store import POLICIES, SheetRef


def parse_policy(raw: object) -> str:
    if not isinstance(raw, str) or raw not in POLICIES:
        raise ValueError('policy must be before_a or after_a')
    return raw


def parse_sheet_ref(raw: object, label: str) -> SheetRef:
    if not isinstance(raw, dict):
        raise ValueError(f'{label} must be an object')
    order_id = raw.get('order_id')
    sheet_id = raw.get('sheet_id')
    directions = raw.get('directions')
    if not isinstance(order_id, str) or not order_id.strip():
        raise ValueError(f'{label}.order_id must be a nonempty string')
    if not isinstance(sheet_id, str) or not sheet_id.strip():
        raise ValueError(f'{label}.sheet_id must be a nonempty string')
    if not isinstance(directions, (list, tuple)) or not directions:
        raise ValueError(f'{label}.directions must be a nonempty array')
    parsed: list[Direction] = []
    for item in directions:
        direction = parse_direction(item)
        if direction not in parsed:
            parsed.append(direction)
    return SheetRef(order_id, sheet_id, tuple(parsed))


def local_sheet_facts(connection, ref: SheetRef):
    """Return (order, sheet, front impression) for a sheet owned by this station."""
    order = get_order(connection, ref.order_id)
    sheet = get_sheet(connection, ref.sheet_id)
    if sheet is None:
        raise NotFound('sheet_not_found', 'sheet is not mounted')
    if sheet.order_id != ref.order_id:
        raise Conflict('sheet_order_mismatch', 'sheet belongs to a different order')
    front = get_first_impression(connection, ref.sheet_id, 'front')
    if front is None:
        raise Conflict('front_required', 'sheet has no front impression')
    back = get_first_impression(connection, ref.sheet_id, 'back')
    if back is not None:
        raise Conflict('back_already_impressed', 'sheet already has a back impression')
    return order, sheet, front
