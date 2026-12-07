"""A coffee shop's busy gevent web worker. Request greenlets take orders while the worker forks.

Every request asks the database for the price of a latte, then creates an order with that
total. The right total is always 450 cents. Meanwhile the worker imports a library lazily,
say for the first QR code on a receipt, and that library looks up C libraries:
ctypes.util.find_library() forks to run ldconfig every time.

Run: python worker.py PORT [--fix]   (prints a JSON summary)
"""

from gevent import monkey

monkey.patch_all()

import sys  # noqa: E402

if "--fix" in sys.argv:
    import fix  # noqa: E402

    fix.defer_third_party_fork_child_hooks()

import ctypes.util  # noqa: E402
import itertools  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import socket  # noqa: E402
import time  # noqa: E402

import gevent  # noqa: E402
import gevent.event  # noqa: E402
import telemetry  # noqa: E402

CONCURRENT_REQUESTS = 20
FORKS = 50  # find_library() calls made by the lazily imported library
REPLY_TIMEOUT_SECONDS = 1

port = int(sys.argv[1])
cart_ids = itertools.count(1)
stop = gevent.event.Event()
lost_replies = 0


class DatabaseConnection:
    """Sends one line, reads the next line back. Like a real driver, it trusts the order."""

    def __init__(self) -> None:
        self._socket = socket.create_connection(("127.0.0.1", port))
        self._socket.settimeout(REPLY_TIMEOUT_SECONDS)
        self._replies = self._socket.makefile("rb")
        self.query(f"HELLO {os.getpid()}")

    def query(self, line: str) -> str:
        self._socket.sendall(line.encode() + b"\n")
        return self._replies.readline().decode().strip()

    def close(self) -> None:
        self._socket.close()


def place_order(database: DatabaseConnection) -> None:
    cart_id = next(cart_ids)
    total_cents = int(database.query("MENU_PRICE latte"))
    database.query(f"CREATE_ORDER {cart_id} {total_cents} {os.getpid()}")


def serve_requests() -> None:
    global lost_replies
    database = DatabaseConnection()
    while not stop.is_set():
        try:
            place_order(database)
        except (TimeoutError, ValueError):
            # The reply never came, or was not a number. Real drivers report this as
            # "lost synchronization with server" and throw the connection away.
            lost_replies += 1
            database.close()
            database = DatabaseConnection()
    database.close()


def main() -> None:
    telemetry.BackgroundExporter()
    requests = [gevent.spawn(serve_requests) for _ in range(CONCURRENT_REQUESTS)]
    gevent.sleep(0.2)

    fork_times = []
    for _ in range(FORKS):
        ctypes.util.find_library("c")
        gevent.sleep(0.01)
        # Just a timestamp: asking the database here would change the timing and hide the bug.
        fork_times.append(time.monotonic())

    stop.set()
    gevent.joinall(requests, timeout=REPLY_TIMEOUT_SECONDS * 3)
    summary = json.loads(DatabaseConnection().query("SUMMARY"))
    print(
        json.dumps(
            {
                **summary,
                "forks": FORKS,
                "lost_replies": lost_replies,
                "fork_times": fork_times,
            }
        )
    )


if __name__ == "__main__":
    main()
