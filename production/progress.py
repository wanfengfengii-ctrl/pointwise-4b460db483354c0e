from dataclasses import dataclass

from press.sheets import Sheet, get_sheet
from production.assignment import Assignment, get_assignment
from production.receipts import Receipt, get_receipt
from production.storage import DatabasePath, NotFound, read_transaction


@dataclass(frozen=True)
class PaperProgress:
    assignment: Assignment
    sheet: Sheet

    @property
    def state(self) -> str:
        if self.sheet.first('back') is not None:
            return 'both_done'
        if self.sheet.first('front') is not None:
            return 'front_done'
        return 'mounted'

    def public(self) -> dict:
        return {**self.sheet.public(), 'order_id': self.assignment.order_id, 'state': self.state}


def get_progress(database: DatabasePath, sheet_id: str) -> PaperProgress:
    with read_transaction(database) as connection:
        assignment = get_assignment(connection, sheet_id)
        sheet = get_sheet(connection, sheet_id)
        if assignment is None or sheet is None:
            raise NotFound('sheet_not_found', 'sheet is not mounted')
        return PaperProgress(assignment, sheet)


def lookup_request(database: DatabasePath, request_id: str) -> Receipt:
    with read_transaction(database) as connection:
        receipt = get_receipt(connection, request_id)
        if receipt is None:
            raise NotFound('request_not_found', 'request number does not exist')
        return receipt
