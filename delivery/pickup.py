from delivery.archive import FinishedRecord, get_finished
from hinge.store import get_finished as get_hinge_finished
from production.storage import DatabasePath, NotFound, read_transaction


def pickup_finished(database: DatabasePath, finished_id: str):
    with read_transaction(database) as connection:
        record = get_finished(connection, finished_id)
        if record is not None:
            return record
        hinge = get_hinge_finished(connection, finished_id)
        if hinge is not None:
            return hinge
        raise NotFound('finished_not_found', 'finished number does not exist')
