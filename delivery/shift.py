from dataclasses import dataclass

from delivery.archive import FinishedRecord, list_finished_by_shift
from hinge.store import HingeFinished, list_finished_by_shift as list_hinge_by_shift
from production.storage import DatabasePath, read_transaction


@dataclass(frozen=True)
class ShiftManifest:
    shift: str
    finished: tuple

    def public(self) -> dict:
        return {'shift': self.shift, 'finished': [record.summary() for record in self.finished]}


def get_shift_manifest(database: DatabasePath, shift: str) -> ShiftManifest:
    with read_transaction(database) as connection:
        ordinary: tuple[FinishedRecord, ...] = list_finished_by_shift(connection, shift)
        hinged: tuple[HingeFinished, ...] = list_hinge_by_shift(connection, shift)
        return ShiftManifest(shift, ordinary + hinged)
