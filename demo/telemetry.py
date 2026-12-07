"""Stands in for a tracing SDK, such as OpenTelemetry's BatchSpanProcessor.

It sends spans from a background thread. After a fork, the child has no threads, so the SDK
registers an after-fork hook that starts the thread again in the child. Real SDKs do exactly
this, and on its own it is harmless.
"""

import os
import threading


class BackgroundExporter:
    def __init__(self) -> None:
        self._start_export_thread()
        os.register_at_fork(after_in_child=self._start_export_thread)

    def _start_export_thread(self) -> None:
        self._wake_up = threading.Event()
        # Under gevent, start() waits for the new "thread" (a greenlet) to begin, and waiting
        # means switching to the gevent hub. In a freshly forked child, that is the problem.
        threading.Thread(target=self._export_forever, daemon=True).start()

    def _export_forever(self) -> None:
        while True:
            self._wake_up.wait(timeout=5)
