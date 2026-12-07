"""Runs the worker against a fresh toy database, without and with the fix, and prints what went wrong.

Run: python run.py [--runs N]
"""

import argparse
import bisect
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent
RESULTS_FILE = HERE.parent / "results" / "latest.json"


def run_worker(*, fix: bool) -> dict:
    server = subprocess.Popen([sys.executable, HERE / "server.py"], stdout=subprocess.PIPE, text=True)
    try:
        port = server.stdout.readline().strip()
        worker_args = [sys.executable, HERE / "worker.py", port] + (["--fix"] if fix else [])
        worker = subprocess.run(worker_args, capture_output=True, text=True, timeout=120, check=True)
        result = json.loads(worker.stdout)
    finally:
        server.kill()
    # For the chart: how many orders had a wrong total once each fork was over.
    wrong_total_times = result.pop("wrong_total_times")
    result["wrong_totals_after_each_fork"] = [
        bisect.bisect_right(wrong_total_times, fork_time) for fork_time in result.pop("fork_times")
    ]
    return result


def describe_example(result: dict) -> list[str]:
    lines = []
    carts_seen = set()
    for order in result["example"]:
        if order["writer_pid"] == order["worker_pid"]:
            notes = ["created by the worker"]
        else:
            notes = [f"created by a forked child (pid {order['writer_pid']})"]
        if order["cart_id"] in carts_seen:
            notes.append("Same cart again: charged twice")
        if order["total_cents"] != result["latte_price_cents"]:
            notes.append(f"The total is order id {order['total_cents']}, read as cents")
        carts_seen.add(order["cart_id"])
        total = f"${order['total_cents'] / 100:,.2f}"
        lines.append(f"  order {order['order_id']}  cart {order['cart_id']:<6}  total {total:<14}  {'. '.join(notes)}")
    return lines


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=5)
    runs = parser.parse_args().runs

    header = f"{'':<12}{'forks':>7}{'orders':>9}{'by a child':>12}{'charged twice':>15}{'wrong total':>13}"
    print(header)
    print("-" * len(header))
    results = {"without_fix": [], "with_fix": []}
    for mode, fix in (("without_fix", False), ("with_fix", True)):
        for _ in range(runs):
            result = run_worker(fix=fix)
            results[mode].append(result)
            print(
                f"{mode.replace('_', ' '):<12}{result['forks']:>7}{result['orders']:>9,}"
                f"{result['created_by_forked_child']:>12}{result['charged_twice']:>15}{result['wrong_total']:>13}"
            )

    example = next((result for result in results["without_fix"] if result["example"]), None)
    if example:
        print("\nWhat the database saw (without the fix):")
        print("\n".join(describe_example(example)))

    RESULTS_FILE.parent.mkdir(exist_ok=True)
    RESULTS_FILE.write_text(json.dumps(results, indent=2) + "\n")


if __name__ == "__main__":
    main()
