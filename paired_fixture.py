import argparse
import json
from contextlib import ExitStack, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from production.http import create_server
from tests import LiveWorkshop, order_data


class Station(LiveWorkshop):
    def __init__(self, database, **kwargs):
        super().__init__(database, **kwargs)
        self.port = 0

    def start(self):
        if self.server is None:
            self.server = create_server(
                self.database, port=self.port, shift=self.shift,
                role=self.role, peer_url=self.peer_url,
                hinge_policy=self.hinge_policy,
            )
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


def hinge_order(order_id, offsets):
    return {
        "order_id": order_id, "width": 3, "height": 1,
        "artwork": {"front": [], "back": [[0, 0]]},
        "allowed_offsets": offsets,
    }


@contextmanager
def hinge_stations(directory, *, policy="before_a",
                   b_offsets=((0, 0), (2, 0), (1, 0)), suffix="1"):
    with ExitStack() as cleanup:
        secondary = Station(Path(directory) / f"b-{suffix}.sqlite", role="secondary",
                            hinge_policy=policy)
        cleanup.callback(secondary.close)
        secondary.start()
        primary = Station(
            Path(directory) / f"a-{suffix}.sqlite", role="primary",
            peer_url=f"http://127.0.0.1:{secondary.server.server_port}",
            hinge_policy=policy,
        )
        cleanup.callback(primary.close)
        primary.start()
        expect(primary.post("/release", **hinge_order("O-A", [(0, 0)])), 201)
        expect(secondary.post("/release", **hinge_order("O-B", list(b_offsets))), 201)
        for station, sheet in ((primary, "A"), (secondary, "B")):
            expect(station.post("/mount", order_id=f"O-{sheet}", sheet_id=sheet, direction="same"))
            expect(station.post("/front", order_id=f"O-{sheet}", sheet_id=sheet,
                                request_id=f"{sheet}-front"))
        yield primary, secondary


def run_pair(directory, *, policy, b_offsets, suffix, a_direction="same", b_direction="same"):
    with hinge_stations(directory, policy=policy, b_offsets=b_offsets,
                        suffix=suffix) as (primary, secondary):
        registration = expect(primary.post(
            f"/hinge-pairs", pair_id=f"P{suffix}", policy=policy,
            a={"order_id": "O-A", "sheet_id": "A", "directions": ["same", "reverse"]},
            b={"order_id": "O-B", "sheet_id": "B", "directions": ["same", "reverse"]},
        ))
        if policy == "after_a":
            expect(primary.post("/hinge-pairs/claim", pair_id=f"P{suffix}",
                                request_id="C1"), 202)
        else:
            expect(primary.post("/hinge-pairs/back", pair_id=f"P{suffix}",
                                request_id="A-back"), 202)
        if a_direction == "reverse":
            expect(primary.post("/mount", order_id="O-A", sheet_id="A", direction="reverse"))
        if b_direction == "reverse":
            expect(secondary.post("/mount", order_id="O-B", sheet_id="B", direction="reverse"))
        if policy == "after_a":
            a_back = expect(primary.post("/hinge-pairs/back", pair_id=f"P{suffix}",
                                         request_id="A-back"))["impression"]
        expect(primary.post("/hinge-pairs/claim", pair_id=f"P{suffix}", request_id="C1"))
        # the secondary can keep working while the primary station is stopped
        primary.close()
        b_back = expect(secondary.post("/hinge-pairs/back", pair_id=f"P{suffix}",
                                       request_id="B-back"))["impression"]
        primary.start()
        if policy == "before_a":
            a_back = expect(primary.post("/hinge-pairs/back", pair_id=f"P{suffix}",
                                         request_id="A-back"))["impression"]
        a_finish = expect(primary.post("/hinge-pairs/finish", pair_id=f"P{suffix}",
                                       request_id="FA", sheet_id="A"))
        b_finish = expect(primary.post(
            "/hinge-pairs/finish", pair_id=f"P{suffix}", request_id="FB", sheet_id="B",
            front_request_id="B-front", back_request_id="B-back"))
        assert a_finish["edge"] != b_finish["edge"]
        return {
            "policy": policy,
            "registration": registration,
            "a_back_points": a_back["points"],
            "b_back_points": b_back["points"],
            "a_finish": {key: a_finish[key] for key in
                         ("finished_id", "edge", "station", "shift")},
            "b_finish": {key: b_finish[key] for key in
                         ("finished_id", "edge", "station", "shift")},
        }


def demo():
    with TemporaryDirectory(prefix="hinge-pair-") as directory:
        results = [
            run_pair(directory, policy="before_a",
                     b_offsets=((0, 0), (2, 0), (1, 0)), suffix="1"),
            run_pair(directory, policy="after_a",
                     b_offsets=((0, 0), (2, 0)), suffix="2",
                     a_direction="reverse", b_direction="reverse"),
        ]
        print(json.dumps(results, ensure_ascii=False, indent=2))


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
