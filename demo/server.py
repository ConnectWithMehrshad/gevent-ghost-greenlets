"""A toy database for a coffee shop. It answers one line per request, in order.

Like PostgreSQL, it never says which request a reply belongs to: a client just reads the next
line on its connection. It keeps every order it creates, so the demo can count what went wrong.

Run: python server.py  (prints the port it listens on)
"""

import itertools
import json
import socketserver
import threading
import time
from collections import Counter

ORDER_IDS = itertools.count(100_000_001)
LATTE_PRICE_CENTS = 450

lock = threading.Lock()
created_orders: list[dict] = []


def summary() -> dict:
    with lock:
        orders = list(created_orders)
    orders_per_cart = Counter(order["cart_id"] for order in orders)
    return {
        "latte_price_cents": LATTE_PRICE_CENTS,
        "orders": len(orders),
        "created_by_forked_child": sum(order["writer_pid"] != order["worker_pid"] for order in orders),
        "charged_twice": sum(count > 1 for count in orders_per_cart.values()),
        "wrong_total": sum(order["total_cents"] != LATTE_PRICE_CENTS for order in orders),
        "example": example(orders),
        "wrong_total_times": sorted(
            order["created_at"] for order in orders if order["total_cents"] != LATTE_PRICE_CENTS
        ),
    }


def example(orders: list[dict]) -> list[dict]:
    """The orders of a cart a forked child ordered again, plus the order whose total became its order id.

    Prefers a cart that got both: one customer charged twice, once with a wrong total.
    """
    orders_by_total = {order["total_cents"]: order for order in orders}
    examples = []
    for ghost in orders:
        wrong = orders_by_total.get(ghost["order_id"])
        if ghost["writer_pid"] != ghost["worker_pid"] and wrong:
            same_cart = [order for order in orders if order["cart_id"] == ghost["cart_id"]]
            rows = sorted(
                {order["order_id"]: order for order in [*same_cart, wrong]}.values(), key=lambda o: o["order_id"]
            )
            if wrong["cart_id"] == ghost["cart_id"]:
                return rows
            examples.append(rows)
    return examples[0] if examples else []


class Connection(socketserver.StreamRequestHandler):
    def handle(self) -> None:
        worker_pid = None
        for line in self.rfile:
            command, *args = line.decode().split()
            if command == "HELLO":
                worker_pid = int(args[0])
                reply = "OK"
            elif command == "MENU_PRICE":
                reply = str(LATTE_PRICE_CENTS)
            elif command == "CREATE_ORDER":
                cart_id, total_cents, writer_pid = (int(arg) for arg in args)
                with lock:
                    order_id = next(ORDER_IDS)
                    created_orders.append(
                        {
                            "order_id": order_id,
                            "cart_id": cart_id,
                            "total_cents": total_cents,
                            "writer_pid": writer_pid,
                            "worker_pid": worker_pid,
                            "created_at": time.monotonic(),
                        }
                    )
                reply = str(order_id)
            elif command == "SUMMARY":
                reply = json.dumps(summary())
            else:
                reply = "ERROR"
            self.wfile.write(reply.encode() + b"\n")


class Server(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = True


if __name__ == "__main__":
    with Server(("127.0.0.1", 0), Connection) as server:
        print(server.server_address[1], flush=True)
        server.serve_forever()
