import sqlite3
from dataclasses import dataclass

from layout.placements import BackPlacementSpec, select_placement
from press.impressions import Impression, record_impression
from press.sheets import require_sheet


@dataclass(frozen=True)
class BackOutcome:
    impression: Impression | None
    reason: str | None = None

    def public(self) -> dict:
        if self.impression is None:
            return {'status': 'pending', 'reason': self.reason, 'impression': None}
        return {'status': 'impressed', 'impression': self.impression.public()}


def impress_back(
    connection: sqlite3.Connection,
    order_id: str,
    sheet_id: str,
    request_id: str,
    spec: BackPlacementSpec,
) -> BackOutcome:
    sheet = require_sheet(connection, sheet_id, order_id)
    previous = sheet.first('back')
    if previous is not None:
        return BackOutcome(previous)

    front = sheet.first('front')
    if front is None:
        return BackOutcome(None, 'front_required')
    placement = select_placement(spec, sheet.direction, front.points)
    if placement is None:
        return BackOutcome(None, 'no_placement')

    impression = record_impression(
        connection,
        order_id=sheet.order_id,
        sheet_id=sheet.sheet_id,
        face='back',
        direction=sheet.direction,
        position=placement.position,
        points=placement.points,
        request_id=request_id,
    )
    return BackOutcome(impression)
