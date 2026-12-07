"""Station-facing workflow for left/right hinge pairs."""

from hinge.edges import (
    choose_edge,
    clear_edges,
    edge_placement,
    neutral_placement,
    opposite,
)
from hinge.feasibility import (
    back_spec_for_order,
    evaluate_after_a,
    evaluate_before_a,
)
from hinge.peer import PeerClient, require_success
from hinge.store import (
    BEFORE_A,
    HingeFinished,
    HingePair,
    find_pair_for_sheet,
    get_pair,
    get_station_finished,
    insert_finished,
    insert_pair,
    list_pair_finished,
    mark_claimed,
    remember_request,
)
from hinge.validation import local_sheet_facts, parse_sheet_ref
from layout.grid import points_json
from press.impressions import (
    Impression,
    get_first_impression,
    record_impression,
)
from press.sheets import require_sheet
from production.receipts import RequestIdentity, bind_first_result, bind_request, check_request
from production.storage import (
    Conflict,
    DatabasePath,
    NotFound,
    WorkshopError,
    read_transaction,
    write_transaction,
)

PRIMARY = 'primary'
SECONDARY = 'secondary'


class HingePending(WorkshopError):
    status = 202

    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(code, message)
        self.details = details or {}


def require_pair(connection, pair_id: str) -> HingePair:
    pair = get_pair(connection, pair_id)
    if pair is None:
        raise NotFound('pair_not_found', 'hinge pair is not registered')
    return pair


def _check_request_binding(connection, request_id: str, pair_id: str, kind: str) -> None:
    from hinge.store import get_request

    bound = get_request(connection, request_id)
    if bound is not None and bound != (pair_id, kind):
        raise Conflict(
            'request_identity_mismatch', 'request number is bound to different parameters'
        )


def _b_snapshot(order, front: Impression) -> dict:
    return {
        'order_id': order.order_id,
        'front': points_json(front.points),
        'back': points_json(order.artwork.back),
        'allowed_offsets': points_json(order.allowed_offsets),
    }


# ---------------------------------------------------------------- registration

def register_primary(
    database: DatabasePath,
    peer: PeerClient,
    policy: str,
    pair_id: str,
    a_raw: object,
    b_raw: object,
) -> HingePair:
    a = parse_sheet_ref(a_raw, 'a')
    b = parse_sheet_ref(b_raw, 'b')
    with read_transaction(database) as connection:
        existing = get_pair(connection, pair_id)
        if existing is not None:
            if existing.a != a or existing.b != b or existing.policy != policy:
                raise Conflict('pair_identity_mismatch', 'pair number is bound to different parameters')
            return existing
        if find_pair_for_sheet(connection, a.sheet_id) is not None:
            raise Conflict('sheet_already_paired', 'A sheet already belongs to a hinge pair')
        order, _sheet, front = local_sheet_facts(connection, a)
        width, height = order.stock.width, order.stock.height
        a_spec = back_spec_for_order(order)
        from hinge.edges import standard_placement

        for direction in a.directions:
            if standard_placement(a_spec, direction, front.points) is None:
                raise Conflict('no_placement', 'A has no legal back placement for a registered direction')
    # The peer runs a separate database: call it outside a local write lock so a
    # rejection leaves nothing to roll back here.
    payload = {
        'pair_id': pair_id, 'policy': policy, 'width': width, 'height': height,
        'a': a.public(), 'b': b.public(),
    }
    reply = require_success(peer.post('/hinge-pairs/register', payload))
    b_spec = reply['b_spec']
    with write_transaction(database) as connection:
        existing = get_pair(connection, pair_id)
        if existing is not None:
            return existing
        if find_pair_for_sheet(connection, a.sheet_id) is not None:
            raise Conflict('sheet_already_paired', 'A sheet already belongs to a hinge pair')
        insert_pair(
            connection, pair_id=pair_id, a=a, b=b, policy=policy,
            width=width, height=height, b_spec=b_spec,
        )
        return require_pair(connection, pair_id)


def register_secondary(
    database: DatabasePath,
    pair_id: str,
    policy: str,
    width: int,
    height: int,
    a_raw: object,
    b_raw: object,
    station_policy: str,
) -> dict:
    if policy != station_policy:
        raise Conflict('policy_mismatch', 'the pair policy does not match this station policy')
    a = parse_sheet_ref(a_raw, 'a')
    b = parse_sheet_ref(b_raw, 'b')
    with write_transaction(database) as connection:
        existing = get_pair(connection, pair_id)
        if existing is not None:
            if existing.a != a or existing.b != b or existing.policy != policy:
                raise Conflict('pair_identity_mismatch', 'pair number is bound to different parameters')
            return {'status': 'registered', 'b_spec': existing.b_spec, 'pair_id': pair_id}
        if find_pair_for_sheet(connection, b.sheet_id) is not None:
            raise Conflict('sheet_already_paired', 'B sheet already belongs to a hinge pair')
        order, _sheet, front = local_sheet_facts(connection, b)
        if order.stock.width != width or order.stock.height != height:
            raise Conflict('dimension_mismatch', 'paired orders must share width and height')
        b_spec = _b_snapshot(order, front)
        insert_pair(
            connection, pair_id=pair_id, a=a, b=b, policy=policy,
            width=width, height=height, b_spec=b_spec,
        )
        return {'status': 'registered', 'b_spec': b_spec, 'pair_id': pair_id}


# --------------------------------------------------------------------- claims

def claim_primary(database: DatabasePath, peer: PeerClient, pair_id: str, request_id: str) -> dict:
    with read_transaction(database) as connection:
        pair = require_pair(connection, pair_id)
        _check_request_binding(connection, request_id, pair_id, 'claim')
        if pair.claimed:
            return {'pair_id': pair_id, 'request_id': request_id, 'status': 'claimed'}
        require_sheet(connection, pair.a.sheet_id, pair.a.order_id)
        a_front = get_first_impression(connection, pair.a.sheet_id, 'front')
        if a_front is None:
            raise HingePending('front_required', 'A has no front impression yet')
        if pair.policy == BEFORE_A:
            order = _order_of(connection, pair.a.order_id)
            result = evaluate_before_a(pair, back_spec_for_order(order), a_front.points)
            if not result.feasible:
                raise Conflict(result.reason, 'the pair cannot be guaranteed for every registered direction')
            target = None
        else:
            a_back = get_first_impression(connection, pair.a.sheet_id, 'back')
            if a_back is None:
                raise HingePending('a_back_required', 'after_a claim waits for the real A back impression')
            edge = _a_edge(pair, a_front, a_back)
            result = evaluate_after_a(pair, edge)
            if not result.feasible:
                raise Conflict(result.reason, 'B cannot cover the edge opposite the fixed A edge')
            target = opposite(edge)
    reply_payload = {'pair_id': pair_id, 'request_id': request_id, 'policy': pair.policy}
    if target is not None:
        reply_payload['target_edge'] = target
    require_success(peer.post('/hinge-pairs/claim', reply_payload))
    with write_transaction(database) as connection:
        pair = require_pair(connection, pair_id)
        if pair.claimed:
            return {'pair_id': pair_id, 'request_id': request_id, 'status': 'claimed'}
        remember_request(connection, request_id, pair_id, 'claim')
        mark_claimed(connection, pair_id, target)
    return {'pair_id': pair_id, 'request_id': request_id, 'status': 'claimed'}


def claim_secondary(
    database: DatabasePath, pair_id: str, request_id: str, policy: str, target_edge: str | None
) -> dict:
    with write_transaction(database) as connection:
        pair = require_pair(connection, pair_id)
        if pair.policy != policy:
            raise Conflict('policy_mismatch', 'the claim policy does not match the registered pair')
        _check_request_binding(connection, request_id, pair_id, 'claim')
        if pair.claimed:
            return {'pair_id': pair_id, 'request_id': request_id, 'status': 'claimed'}
        order, _sheet, front = local_sheet_facts(connection, pair.b)
        spec = back_spec_for_order(order)
        if pair.policy == BEFORE_A:
            from hinge.edges import neutral_placement

            if target_edge is not None:
                raise Conflict('policy_mismatch', 'before_a claims carry no fixed target edge')
            for direction in pair.b.directions:
                if neutral_placement(spec, direction, front.points) is None:
                    raise Conflict('edge_uncovered', 'B cannot stay neutral for a registered direction')
        else:
            if target_edge not in ('left', 'right'):
                raise Conflict('edge_uncovered', 'after_a claim requires a fixed target edge')
            for direction in pair.b.directions:
                if edge_placement(spec, direction, front.points, target_edge) is None:
                    raise Conflict('edge_uncovered', 'B cannot keep the required edge clear')
        remember_request(connection, request_id, pair_id, 'claim')
        mark_claimed(connection, pair_id, target_edge)
    return {'pair_id': pair_id, 'request_id': request_id, 'status': 'claimed'}


def _order_of(connection, order_id: str):
    from orders.catalog import get_order

    return get_order(connection, order_id)


def _a_edge(pair: HingePair, a_front: Impression, a_back: Impression) -> str:
    from layout.grid import Grid

    grid = Grid(pair.width, pair.height)
    edge = choose_edge(clear_edges(a_front.points, a_back.points, grid))
    if edge is None:
        raise Conflict('no_clear_edge', 'A keeps neither binding edge clear')
    return edge


# ---------------------------------------------------------------- back press

def press_primary_back(
    database: DatabasePath, pair_id: str, request_id: str
) -> Impression:
    pending = None
    with write_transaction(database) as connection:
        pair = require_pair(connection, pair_id)
        sheet = require_sheet(connection, pair.a.sheet_id, pair.a.order_id)
        identity = RequestIdentity(request_id, pair.a.order_id, pair.a.sheet_id, 'back')
        receipt = check_request(connection, identity)
        if receipt is not None and receipt.impression is not None:
            return receipt.impression
        existing_back = get_first_impression(connection, pair.a.sheet_id, 'back')
        if existing_back is not None:
            return existing_back
        if pair.policy == BEFORE_A and not pair.claimed:
            raise HingePending('claim_required', 'before_a policy requires a claim before the A back press')
        front = get_first_impression(connection, pair.a.sheet_id, 'front')
        if front is None:
            raise HingePending('front_required', 'A has no front impression yet')
        if sheet.direction not in pair.a.directions:
            raise Conflict('direction_not_registered', 'current mount direction is not registered for A')
        order = _order_of(connection, pair.a.order_id)
        from hinge.edges import standard_placement

        placement = standard_placement(back_spec_for_order(order), sheet.direction, front.points)
        bind_request(connection, identity)
        if placement is None:
            pending = (
                'no_placement', 'no approved offset avoids the front points',
                {'order_id': pair.a.order_id, 'sheet_id': pair.a.sheet_id,
                 'request_id': request_id},
            )
        else:
            impression = record_impression(
                connection,
                order_id=pair.a.order_id,
                sheet_id=pair.a.sheet_id,
                face='back',
                direction=sheet.direction,
                position=placement.position,
                points=placement.points,
                request_id=request_id,
            )
            bind_first_result(connection, identity, impression)
            return impression
    # The write attempt rolled back; persist just the pending request identity.
    with write_transaction(database) as connection:
        bind_request(connection, RequestIdentity(request_id, pair.a.order_id, pair.a.sheet_id, 'back'))
    raise HingePending(*pending)


def press_secondary_back(
    database: DatabasePath, pair_id: str, request_id: str
) -> Impression:
    pending = None
    with write_transaction(database) as connection:
        pair = require_pair(connection, pair_id)
        sheet = require_sheet(connection, pair.b.sheet_id, pair.b.order_id)
        identity = RequestIdentity(request_id, pair.b.order_id, pair.b.sheet_id, 'back')
        receipt = check_request(connection, identity)
        if receipt is not None and receipt.impression is not None:
            return receipt.impression
        existing_back = get_first_impression(connection, pair.b.sheet_id, 'back')
        if existing_back is not None:
            return existing_back
        if not pair.claimed:
            raise HingePending('claim_required', 'B can only be back-pressed after the pair is claimed')
        front = get_first_impression(connection, pair.b.sheet_id, 'front')
        if front is None:
            raise HingePending('front_required', 'B has no front impression yet')
        if sheet.direction not in pair.b.directions:
            raise Conflict('direction_not_registered', 'current mount direction is not registered for B')
        order = _order_of(connection, pair.b.order_id)
        spec = back_spec_for_order(order)
        if pair.b_target_edge is None:
            placement = neutral_placement(spec, sheet.direction, front.points)
        else:
            placement = edge_placement(spec, sheet.direction, front.points, pair.b_target_edge)
        bind_request(connection, identity)
        if placement is None:
            pending = (
                'no_placement', 'no approved offset satisfies the edge requirement',
                {'order_id': pair.b.order_id, 'sheet_id': pair.b.sheet_id,
                 'request_id': request_id},
            )
        else:
            impression = record_impression(
                connection,
                order_id=pair.b.order_id,
                sheet_id=pair.b.sheet_id,
                face='back',
                direction=sheet.direction,
                position=placement.position,
                points=placement.points,
                request_id=request_id,
            )
            bind_first_result(connection, identity, impression)
            return impression
    with write_transaction(database) as connection:
        bind_request(connection, RequestIdentity(request_id, pair.b.order_id, pair.b.sheet_id, 'back'))
    raise HingePending(*pending)


# ------------------------------------------------------------------ signing

def finish_primary(
    database: DatabasePath,
    peer: PeerClient | None,
    shift: str,
    pair_id: str,
    request_id: str,
    sheet_id: str,
    b_front_request: str | None,
    b_back_request: str | None,
) -> HingeFinished:
    with read_transaction(database) as connection:
        pair = require_pair(connection, pair_id)
        _check_request_binding(connection, request_id, pair_id, 'finish')
        if sheet_id == pair.a.sheet_id:
            station = PRIMARY
        elif sheet_id == pair.b.sheet_id:
            station = SECONDARY
        else:
            raise Conflict('sheet_not_in_pair', 'sheet does not belong to this hinge pair')
        prior = get_station_finished(connection, pair_id, station)
        if prior is not None:
            return prior
    if not pair.claimed:
        raise HingePending('claim_required', 'the pair must be claimed before signing')
    if station == PRIMARY:
        return _finish_a(database, pair, request_id, shift)
    return _finish_b(database, peer, pair, request_id, shift, b_front_request, b_back_request)


def _finish_a(database: DatabasePath, pair: HingePair, request_id: str, shift: str) -> HingeFinished:
    with read_transaction(database) as connection:
        sheet = require_sheet(connection, pair.a.sheet_id, pair.a.order_id)
        front = get_first_impression(connection, pair.a.sheet_id, 'front')
        back = get_first_impression(connection, pair.a.sheet_id, 'back')
    if front is None:
        raise HingePending('front_required', 'A has no front impression yet')
    if back is None:
        raise HingePending('back_required', 'A has no back impression yet')
    edge = _a_edge(pair, front, back)
    record = HingeFinished(
        pair_id=pair.pair_id, edge=edge, station=PRIMARY, shift=shift,
        finished_id=f'F-{pair.a.sheet_id}', order_id=pair.a.order_id,
        sheet_id=pair.a.sheet_id, front=front, back=back,
    )
    with write_transaction(database) as connection:
        if get_station_finished(connection, pair.pair_id, PRIMARY) is not None:
            return get_station_finished(connection, pair.pair_id, PRIMARY)
        remember_request(connection, request_id, pair.pair_id, 'finish')
        insert_finished(connection, record)
    return record


def _finish_b(
    database: DatabasePath,
    peer: PeerClient | None,
    pair: HingePair,
    request_id: str,
    shift: str,
    b_front_request: str | None,
    b_back_request: str | None,
) -> HingeFinished:
    if peer is None:
        raise Conflict('peer_required', 'a primary station needs a peer URL to verify B receipts')
    if not isinstance(b_front_request, str) or not b_front_request.strip():
        raise ValueError('front_request_id is required to sign B')
    if not isinstance(b_back_request, str) or not b_back_request.strip():
        raise ValueError('back_request_id is required to sign B')
    with read_transaction(database) as connection:
        a_record = get_station_finished(connection, pair.pair_id, PRIMARY)
    if a_record is None:
        raise HingePending('a_finish_required', 'A must be signed before B')
    expected_edge = opposite(a_record.edge)
    front = _verify_peer_receipt(peer, b_front_request, pair, 'front')
    back = _verify_peer_receipt(peer, b_back_request, pair, 'back')
    from layout.grid import Grid

    grid = Grid(pair.width, pair.height)
    from hinge.edges import edge_is_clear

    if not edge_is_clear(front.points, back.points, expected_edge, grid):
        raise Conflict('edge_collision', 'B real impressions do not keep the required edge clear')
    if back.direction not in pair.b.directions:
        raise Conflict('receipt_mismatch', 'B back impression direction was not registered')
    record = HingeFinished(
        pair_id=pair.pair_id, edge=expected_edge, station=SECONDARY, shift=shift,
        finished_id=f'F-{pair.b.sheet_id}', order_id=pair.b.order_id,
        sheet_id=pair.b.sheet_id, front=front, back=back,
    )
    with write_transaction(database) as connection:
        existing = get_station_finished(connection, pair.pair_id, SECONDARY)
        if existing is not None:
            return existing
        remember_request(connection, request_id, pair.pair_id, 'finish')
        insert_finished(connection, record)
    return record


def _verify_peer_receipt(peer: PeerClient, request_id: str, pair: HingePair, face: str) -> Impression:
    reply = require_success(peer.get('/sheet', {'request_id': request_id}))
    if reply.get('status') != 'impressed' or not reply.get('impression'):
        raise Conflict('receipt_mismatch', f'{face} request has no successful first impression at the peer')
    impression = Impression.from_public(reply['impression'])
    if impression.face != face:
        raise Conflict('receipt_mismatch', f'{face} request points to the wrong face')
    if impression.order_id != pair.b.order_id or impression.sheet_id != pair.b.sheet_id:
        raise Conflict('receipt_mismatch', 'receipt belongs to a different sheet')
    return impression


# -------------------------------------------------------------------- queries

def query_pair(database: DatabasePath, pair_id: str) -> dict:
    with read_transaction(database) as connection:
        pair = require_pair(connection, pair_id)
        finished = list_pair_finished(connection, pair_id)
        return {
            'pair_id': pair.pair_id,
            'a': pair.a.public(),
            'b': pair.b.public(),
            'policy': pair.policy,
            'width': pair.width,
            'height': pair.height,
            'claimed': pair.claimed,
            'b_target_edge': pair.b_target_edge,
            'finished': [record.public() for record in finished],
        }


def is_hinge_sheet(database: DatabasePath, sheet_id: str) -> bool:
    with read_transaction(database) as connection:
        return find_pair_for_sheet(connection, sheet_id) is not None
