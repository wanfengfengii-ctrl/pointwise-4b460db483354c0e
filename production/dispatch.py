from collections.abc import Callable

from layout.orientation import Direction
from layout.proof import Proof, build_back_spec, build_proof
from orders.catalog import get_order
from press.back import BackOutcome, impress_back
from press.front import impress_front
from press.impressions import Impression
from press.mounting import mount_sheet
from press.sheets import Sheet, require_sheet
from production.assignment import claim_sheet
from production.receipts import RequestIdentity, bind_first_result, bind_request, check_request
from production.storage import DatabasePath, read_transaction, write_transaction


BackPreflight = Callable[[RequestIdentity, Sheet], None]


def request_proof(
    database: DatabasePath, order_id: str, direction: Direction, front_points: object
) -> Proof:
    with read_transaction(database) as connection:
        order = get_order(connection, order_id)
    return build_proof(order, direction, front_points)


def assign_and_mount(
    database: DatabasePath, order_id: str, sheet_id: str, direction: Direction
) -> Sheet:
    with write_transaction(database) as connection:
        order = get_order(connection, order_id)
        assignment = claim_sheet(connection, order.order_id, sheet_id)
        return mount_sheet(connection, assignment.order_id, assignment.sheet_id, direction)


def submit_front(
    database: DatabasePath, order_id: str, sheet_id: str, request_id: str
) -> Impression:
    identity = RequestIdentity(request_id, order_id, sheet_id, 'front')
    with write_transaction(database) as connection:
        previous = check_request(connection, identity)
        if previous is not None and previous.impression is not None:
            return previous.impression
        order = get_order(connection, order_id)
        require_sheet(connection, sheet_id, order_id)
        bind_request(connection, identity)
        result = impress_front(connection, order, sheet_id, request_id)
        bind_first_result(connection, identity, result)
        return result


def submit_back(
    database: DatabasePath,
    order_id: str,
    sheet_id: str,
    request_id: str,
    *,
    before_back_write: BackPreflight | None = None,
) -> BackOutcome:
    identity = RequestIdentity(request_id, order_id, sheet_id, 'back')
    with read_transaction(database) as connection:
        previous = check_request(connection, identity)
        if previous is not None and previous.impression is not None:
            return BackOutcome(previous.impression)
        order = get_order(connection, order_id)
        checked_sheet = require_sheet(connection, sheet_id, order_id)
    spec = build_back_spec(order)
    if before_back_write is not None:
        before_back_write(identity, checked_sheet)

    with write_transaction(database) as connection:
        receipt = bind_request(connection, identity)
        if receipt.impression is not None:
            return BackOutcome(receipt.impression)
        outcome = impress_back(connection, order_id, sheet_id, request_id, spec)
        if outcome.impression is not None:
            bind_first_result(connection, identity, outcome.impression)
        return outcome
