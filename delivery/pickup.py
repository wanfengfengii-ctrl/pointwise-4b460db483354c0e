from delivery.archive import FinishedRecord, get_finished
from production.storage import DatabasePath, NotFound, read_transaction


def pickup_finished(database: DatabasePath, finished_id: str) -> FinishedRecord:
    with read_transaction(database) as connection:
        record = get_finished(connection, finished_id)
        if record is None:
            raise NotFound('finished_not_found', 'finished number does not exist')
        return record
