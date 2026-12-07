from delivery.archive import FinishedRecord, find_finished_by_sheet, store_finished
from delivery.inspection import inspect_sheet
from production.storage import Conflict, DatabasePath, write_transaction


def finish_sheet(
    database: DatabasePath, order_id: str, sheet_id: str, shift: str
) -> FinishedRecord | None:
    with write_transaction(database) as connection:
        prior = find_finished_by_sheet(connection, sheet_id)
        if prior is not None:
            if prior.order_id != order_id:
                raise Conflict('sheet_order_mismatch', 'finished sheet belongs to a different order')
            return prior

        inspection = inspect_sheet(connection, order_id, sheet_id)
        if inspection.front is None or inspection.back is None:
            return None
        return store_finished(
            connection, inspection.order_id, inspection.sheet_id, shift,
            inspection.front, inspection.back,
        )
