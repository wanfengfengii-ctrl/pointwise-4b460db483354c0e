import argparse
import json
from contextlib import ExitStack, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from production.http import create_server
from tests import LiveWorkshop, order_data


class Station(LiveWorkshop):
    def __init__(self, database):
        super().__init__(database)
        self.port = 0

    def start(self):
        if self.server is None:
            self.server = create_server(self.database, port=self.port, shift=self.shift)
            self.port = self.server.server_port
            self.thread = Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01})
            self.thread.start()
        return self

    def discard_reply(self, route, **data):
        self.post(route, **data)


def expect(response, status=200):
    actual, body = response
    if actual != status:
        raise AssertionError(f"HTTP {actual}, expected {status}: {body}")
    return body


@contextmanager
def prepared_pair(directory, *, b_offsets=((0, 0), (2, 0), (1, 0))):
    with ExitStack() as cleanup:
        stations = []
        for name, sheet, offsets in (("primary", "A", ((0, 0),)), ("secondary", "B", b_offsets)):
            station = Station(Path(directory) / (name + ".sqlite"))
            cleanup.callback(station.close)
            station.start()
            order_id = "O-" + sheet
            expect(station.post("/release", **order_data(
                order_id, width=3, front=[], back=[[0, 0]], offsets=offsets,
            )), 201)
            expect(station.post("/mount", order_id=order_id, sheet_id=sheet, direction="same"))
            expect(station.post("/front", order_id=order_id, sheet_id=sheet, request_id=sheet + "-front"))
            stations.append(station)
        yield tuple(stations)


def demo():
    with TemporaryDirectory(prefix="hinge-pair-") as directory, prepared_pair(directory) as (a, b):
        a_ref = {"order_id": "O-A", "sheet_id": "A"}
        b_ref = {"order_id": "O-B", "sheet_id": "B"}
        expect(a.get("/sheet", sheet_id="B"), 404)
        expect(b.get("/sheet", sheet_id="A"), 404)
        first_a = expect(a.post("/back", **a_ref, request_id="A-back"))["impression"]
        finished_a = expect(a.post("/finish", **a_ref))
        a.close()
        b.discard_reply("/back", **b_ref, request_id="B-back")
        first_b = expect(b.get("/sheet", request_id="B-back"))["impression"]
        finished_b = expect(b.post("/finish", **b_ref))
        b.restart("night")
        replay_b = expect(b.post("/back", **b_ref, request_id="B-back"))["impression"]
        a.start()
        for station, first, archive in ((a, first_a, finished_a), (b, first_b, finished_b)):
            assert archive["back"] == first
            assert archive["front"]["points"] == []
            assert first["points"] == [[0, 0]]
            assert expect(station.get("/pickup", finished_id=archive["finished_id"])) == archive
        assert first_b == replay_b
        print(json.dumps({"primary": finished_a, "secondary": finished_b}, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description="Run the hinge-pair sample through the workshop API")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo")
    serve = commands.add_parser("serve")
    serve.add_argument("host", choices=["127.0.0.1"])
    serve.add_argument("port", type=int)
    args = parser.parse_args()
    if args.command == "demo":
        demo()
        return
    with create_server("workshop.sqlite", port=args.port) as server:
        print(f"http://{args.host}:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
