"""The fix: run third-party after-fork hooks on the gevent hub's next turn, not inside fork().

A child that runs a subprocess calls exec() before the hub ever gets a turn, so the hooks
never run there and nothing wakes up the parent's greenlets. A child that keeps running
gevent, such as a Gunicorn worker forked from its master, runs the hooks before it does
anything else.

Hooks from the standard library and gevent still run inside fork(): they never wait on the
hub, and some must run before anything else in the child.

Install it right after monkey-patching, before importing libraries that register hooks.
"""

import os
import sys

import gevent
from gevent import monkey

_register_at_fork = os.register_at_fork
_PACKAGES_THAT_RUN_INSIDE_FORK = frozenset(sys.stdlib_module_names) | {"gevent"}


def _runs_inside_fork(hook) -> bool:
    package = (getattr(hook, "__module__", None) or "").partition(".")[0]
    return package in _PACKAGES_THAT_RUN_INSIDE_FORK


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
