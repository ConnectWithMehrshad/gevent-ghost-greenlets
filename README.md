# 👻 Ghost greenlets

**How a forked process charged one customer twice for a latte: once $4.50, and once $1,000,141.97.**

When a gevent process forks, the child can wake up copies of the parent's paused requests. They run a second time, on the parent's own database connections, and read each other's replies. This repo reproduces the bug with one command, shows what the database receives, and fixes it in about 20 lines.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/wrong-totals-dark.svg">
  <img alt="Line chart: without the fix, orders with a wrong total climb to 25–28 per run over 50 forks. With the fix the line stays at 0." src="docs/wrong-totals-light.svg">
</picture>

## TL;DR

- 🧨 **The trigger:** a gevent process forks while it serves requests. Forks hide in unexpected places, such as `ctypes.util.find_library()`, which a library can call dozens of times when it's first imported.
- 🪝 **What makes it dangerous:** a library has registered an after-fork hook that starts a thread. OpenTelemetry's `BatchSpanProcessor` and `PeriodicExportingMetricReader` both do this.
- 👻 **What goes wrong:** under gevent, starting a thread switches to the gevent hub. In the brand-new child, the hub resumes copies of the parent's request greenlets. They run on the parent's sockets, so they send writes a second time and steal the parent's replies.
- 🩹 **The fix:** run third-party after-fork hooks on the hub's next turn instead of inside `fork()`. A child that starts a subprocess calls `exec()` before that turn comes, so nothing wakes up.

## ☕ The story

> A made-up example. The mechanism is real.

A coffee shop runs its ordering API on Django, Gunicorn and gevent workers, with OpenTelemetry for tracing. To place an order, the API asks the database for the price of a latte (450 cents), then creates the order and gets back its order id.

Receipts can show a QR code. The library that draws them is imported lazily, on the first request that needs one, and that import looks up C libraries with `ctypes.util.find_library()`. On Linux, every lookup forks to run `ldconfig`.

One morning a customer opens their bank app and finds two charges for one latte: **$4.50, and $1,000,141.97.** The second total is the id of the first order, read as cents.

The error tracker has a few more clues, a small, steady stream of database errors that nobody can explain:

```text
lost synchronization with server: got message type "…", length …
insufficient data in "D" message
unexpected field count in "D" message
expected authentication request from server, but received …
```

They all have the same cause: a request that ran twice on one connection. If you've seen these errors in a gevent app, this repo may explain them.

## ▶️ Run it

```bash
docker compose run --rm demo
```

🐧 It runs in Docker so you get Linux on any machine. The trigger used here, `ctypes.util.find_library()`, forks to run `ldconfig` on Linux, but not on macOS or Windows. On Linux you can also run it directly:

```bash
pip install gevent
python demo/run.py
```

The demo starts a toy database and a busy gevent worker. The worker has 20 request greenlets taking latte orders, and a tracing SDK stand-in with an after-fork hook. Meanwhile it calls `find_library()` 50 times, as a lazily imported library would. Each mode runs 5 times:

```text
              forks   orders  by a child  charged twice  wrong total
--------------------------------------------------------------------
without fix      50   17,489          29             29           27
without fix      50   17,843          28             28           28
without fix      50   17,906          25             25           25
without fix      50   18,768          27             27           27
without fix      50   17,373          27             27           26
with fix         50   18,194           0              0            0
with fix         50   17,021           0              0            0
with fix         50   17,780           0              0            0
with fix         50   17,741           0              0            0
with fix         50   17,208           0              0            0

What the database saw (without the fix):
  order 100014197  cart 14173   total $4.50           created by a forked child (pid 67)
  order 100014202  cart 14173   total $1,000,141.97   created by the worker. Same cart again: charged twice. The total is order id 100014197, read as cents
```

🎲 It's a race, so your numbers will differ. The pattern doesn't: every run without the fix corrupts orders, and every run with the fix corrupts none. The last two lines are the story above.

## 🧵 What happened to that latte

Like the PostgreSQL protocol, the toy database answers in order and never says which request a reply belongs to.

```mermaid
sequenceDiagram
    autonumber
    participant W as Worker<br/>request greenlet
    participant C as Forked child<br/>copy of that greenlet
    participant DB as Database<br/>one shared connection

    W->>DB: MENU_PRICE latte
    Note over W,C: The worker forks for a subprocess.<br/>The child's copy of this greenlet<br/>is also waiting for the price
    DB-->>C: 450 (meant for the worker)
    C->>DB: CREATE_ORDER cart 14173, total 450
    DB-->>W: order 100014197 (meant for the child)
    Note over W: The worker reads the order id as the price
    W->>DB: CREATE_ORDER cart 14173, total 100,014,197
    DB-->>W: order 100014202
```

Two things went wrong:

- ♊ **A duplicate write:** the child created an order for cart 14173, and so did the worker. The customer is charged twice.
- 🔀 **Crossed replies:** the child read the worker's reply. The worker then read the child's reply, an order id, as the price.

🔁 The other common order of events: the worker creates its order first, the child creates the same order again, and the next customer on that connection gets the $1M total. The demo prints whichever it finds.

## 🧠 Why the child runs the parent's code

```mermaid
flowchart TD
    A["A greenlet calls ctypes.util.find_library()<br/>gevent's subprocess calls os.fork()"] --> B["The child is a copy of the worker:<br/>every greenlet, paused mid-request,<br/>and every open socket"]
    B --> C["CPython runs the after-fork hooks in the child"]
    C --> D["A tracing SDK's hook starts its export thread again"]
    D --> E["Under gevent, Thread.start() waits for the thread to begin.<br/>Waiting means switching to the gevent hub"]
    E --> F["The hub runs whatever is ready:<br/>the copies of the parent's request greenlets"]
    F --> G["👻 They send queries and read replies<br/>on the parent's database sockets"]
    G --> H["The child finally calls exec(ldconfig).<br/>The ghosts are gone, the damage stays"]
```

Step by step:

1. 🧬 `fork()` copies the whole process: every greenlet, paused wherever it was, and every open socket. Parent and child now share each database connection.
2. 🪝 In the child, CPython runs every hook registered with `os.register_at_fork(after_in_child=...)`. Plain CPython `subprocess` forks in C and skips these hooks, but gevent's `subprocess` calls `os.fork()` from Python, so the hooks run.
3. 🧵 A tracing SDK's hook starts its export thread again, since a forked child has no threads. On its own this is reasonable: see [`demo/telemetry.py`](demo/telemetry.py).
4. 🔄 Under gevent, threads are greenlets. `Thread.start()` waits until the new thread is running, and in gevent, waiting means switching to the hub.
5. 👻 The hub runs whatever is ready, and in the child that includes copies of the parent's request greenlets. Some have a reply waiting, and some are about to send a query.
6. 💥 They use the parent's sockets: they send writes the parent also sends, and they read replies meant for the parent.
7. 🚪 The child reaches `exec()` and disappears, but the duplicate writes and crossed replies stay.

## 📊 How often a fork hurts

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/damage-per-fork-dark.svg">
  <img alt="Bar chart of 250 forks without the fix: 142 did no harm, 88 corrupted one order, 15 corrupted two, 5 corrupted three or more." src="docs/damage-per-fork-light.svg">
</picture>

Without the fix, more than 2 in 5 forks corrupted at least one order. A library that forks 50 times when it's first imported is almost certain to hit this. In production, the rate depends on how many requests are in flight at the moment of the fork.

## 🩹 The fix

Don't run third-party after-fork hooks inside `fork()`. Queue them as a greenlet for the hub's next turn ([`demo/fix.py`](demo/fix.py)):

```python
def _register_at_fork_deferring_child_hooks(*, before=None, after_in_parent=None, after_in_child=None) -> None:
    if after_in_child is not None and not _runs_inside_fork(after_in_child):
        hook = after_in_child

        def after_in_child() -> None:
            # A greenlet, not a loop callback, because the hook may block (it starts a thread).
            gevent.spawn_raw(hook)

    hooks = {"before": before, "after_in_parent": after_in_parent, "after_in_child": after_in_child}
    # os.register_at_fork() rejects None, so pass only the hooks that were given.
    _register_at_fork(**{name: hook for name, hook in hooks.items() if hook is not None})


def defer_third_party_fork_child_hooks() -> None:
    """Covers hooks registered from now on, in a process whose threads gevent has patched."""
    if monkey.is_module_patched("threading"):
        os.register_at_fork = _register_at_fork_deferring_child_hooks
```

```mermaid
flowchart LR
    F["fork()"] --> H{"A library's<br/>after-fork hook"}
    H -- "without the fix:<br/>runs inside fork()" --> W["Waits on the hub"] --> G["👻 The parent's greenlets<br/>run in the child"]
    H -- "with the fix:<br/>queued for the hub's next turn" --> Q{"What does<br/>the child do?"}
    Q -- "exec() a subprocess" --> X["✅ The hub never runs,<br/>the hook never runs"]
    Q -- "keeps running gevent,<br/>like a Gunicorn worker" --> R["✅ The hook runs first,<br/>before any request"]
```

- 🚪 **A child that starts a subprocess** calls `exec()` before the hub gets a turn, so nothing from the parent wakes up. The hook doesn't run either, and it doesn't need to: the process is about to be replaced.
- 🦄 **A child that keeps running gevent**, like a Gunicorn worker forked from its master, runs the hook on its first hub turn, before it serves anything.
- 🐍 **Hooks from the standard library and gevent** still run inside `fork()`. They never wait on the hub, and some, like `threading`'s own, must run before anything else in the child.

Install it right after monkey-patching, before importing anything that registers fork hooks:

```python
from gevent import monkey

monkey.patch_all()

import fix

fix.defer_third_party_fork_child_hooks()

# Now import your framework, tracing SDK, and so on.
```

It only covers hooks registered after it's installed, in a process that gevent has patched.

### Other ways out

| Option | What it does | Catch |
|---|---|---|
| Defer third-party hooks (this repo) | Covers every library's hook at once | Replaces `os.register_at_fork`, and only covers hooks registered after it's installed |
| Fork at startup, not while serving | For example, import the QR-code library when the worker boots | Covers only the forks you know about. A new `subprocess` call brings the bug back |
| Avoid hooks that start threads | Pick or configure libraries that don't start threads after fork | Hard to keep up: hooks arrive through indirect dependencies |

## 🩺 Am I affected?

```mermaid
flowchart TD
    A{"Does the process run gevent<br/>with threading monkey-patched?"} -- no --> OK["✅ Not this bug"]
    A -- yes --> B{"Does a library register an after-fork hook<br/>that starts a thread or waits on something?<br/>e.g. OpenTelemetry's exporters"}
    B -- no --> OK
    B -- yes --> C{"Does the process fork while serving?<br/>subprocess, ctypes.util.find_library(),<br/>a lazy import of a C library wrapper"}
    C -- no --> OK
    C -- yes --> BAD["👻 Affected: in-flight requests can run twice<br/>and read each other's replies"]
```

### Find the hooks and the forks

List every after-fork hook. Run this first thing, before monkey-patching or other imports:

```python
import os

_register_at_fork = os.register_at_fork


def report_fork_hooks(**hooks):
    hook = hooks.get("after_in_child")
    if hook is not None:
        print("after-fork hook:", getattr(hook, "__module__", "?"), getattr(hook, "__qualname__", hook))
    _register_at_fork(**hooks)


os.register_at_fork = report_fork_hooks
```

```text
after-fork hook: threading _after_fork
after-fork hook: logging _after_at_fork_child_reinit_locks
after-fork hook: random Random.seed
after-fork hook: opentelemetry.sdk._shared_internal BatchProcessor.__init__.<locals>._after_in_child
```

Find out who forks, with an audit hook:

```python
import sys
import traceback


def report_forks(event, args):
    if event == "os.fork":
        print("fork() called from:", file=sys.stderr)
        traceback.print_stack(limit=8)


sys.addaudithook(report_forks)
```

```text
fork() called from:
  File ".../ctypes/util.py", line 401, in _findSoname_ldconfig
    with subprocess.Popen(['/sbin/ldconfig', '-p'],
  File ".../gevent/subprocess.py", line 789, in __init__
  ...
```

## 📚 Prior reports

This mechanism was reported before. Statuses below are as of December 2026:

- 📖 **gevent's docs** say that greenlets scheduled in the parent stay scheduled in a forked child ([`gevent.os`](https://www.gevent.org/api/gevent.os.html)). This is intended, long-standing behaviour.
- 🐛 **[gevent #2196](https://github.com/gevent/gevent/issues/2196):** an after-fork hook that yields lets the child of a subprocess run the parent's greenlets, which corrupts the parent's TLS connections (`bad record mac`). It names OpenTelemetry, Sentry and filelock as libraries with such hooks.
- 🐛 **[gevent #2202](https://github.com/gevent/gevent/issues/2202) and [#2204](https://github.com/gevent/gevent/issues/2204):** small repros of forked children running the parent's greenlets, both queued ones and ones that were blocked at the fork.
- 🚧 **Fixes inside gevent:** [#2200](https://github.com/gevent/gevent/pull/2200) is open but stalled. [#2203](https://github.com/gevent/gevent/pull/2203) and [#2205](https://github.com/gevent/gevent/pull/2205) were declined, because programs rely on greenlets that keep running in a forked child.
- 🔭 **OpenTelemetry's fork hooks under gevent** cause other trouble too: [#3897](https://github.com/open-telemetry/opentelemetry-python/issues/3897) and [#3884](https://github.com/open-telemetry/opentelemetry-python/issues/3884).

What this repo adds:

- 💸 **Silent wrong data.** With a protocol that doesn't encrypt or check each message, a stolen reply can look perfectly valid. The result is a double charge and a $1M latte, with no error at all.
- 🧨 **A hidden trigger:** `ctypes.util.find_library()` forking during a lazy import, with no `subprocess` call in your own code.
- 🩹 **A fix in your own app.** It leaves gevent's fork behaviour alone for everything else, so it doesn't run into the objection to the gevent PRs.

## 📁 What's in the repo

| File | Role |
|---|---|
| [`demo/server.py`](demo/server.py) | A toy coffee-shop database. It answers in order and records every order |
| [`demo/worker.py`](demo/worker.py) | A busy gevent worker: 20 request greenlets take orders while it forks 50 times |
| [`demo/telemetry.py`](demo/telemetry.py) | Stands in for a tracing SDK with an after-fork hook that starts a thread |
| [`demo/fix.py`](demo/fix.py) | The fix |
| [`demo/run.py`](demo/run.py) | Runs everything without and with the fix, then prints the results |
| [`scripts/chart.py`](scripts/chart.py) | Draws the charts from `results/latest.json`. No dependencies |

## ⚠️ Caveats

- 🧪 The toy protocol stands in for PostgreSQL's: replies don't name their request, so a client trusts their order. Real drivers often notice crossed replies and raise the errors above. When a stolen reply has the expected shape, like a number where a price should be, nothing notices.
- 🎲 The numbers depend on timing: CPU speed, load, and how many requests are in flight. Even asking the database for a count after each fork changes the timing enough to hide the bug, so the worker only records timestamps.
- 🔬 Tested with Python 3.14.10 and gevent 26.9.0 in Docker.

## 📄 License

[MIT](LICENSE)
