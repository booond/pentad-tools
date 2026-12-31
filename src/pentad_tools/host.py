"""Versioned in-process owner adapter for trusted local desktop hosts.

Hosts install the package in their own Python interpreter; no dynamic sys.path
probing or importing files supplied by a launcher. Each request gets a fresh
session. Cancellation is cooperative for Python loops and kills only children
owned by this session; the engine's Job handles partial output rollback.
"""
import threading
from .engine import pentad_file_tool as engine
from .engine import pentad_tool_core as core
from .runner import validate

from . import HOST_PROTOCOL
_ERROR_CODES = {"invalid-input", "invalid-response", "unavailable", "unsupported", "timeout", "io"}


class FileSession:
    """One file request. run() is synchronous; cancel() may be called from
    another thread, including before run(). No UI, signal handlers, caches or
    host globals are installed. Never retry a started writing request."""

    def __init__(self):
        self._scope = core.CancelScope()
        self._lock = threading.Lock()
        self._started = False

    def cancel(self, reason="cancelled"):
        return self._scope.cancel(reason)

    def run(self, payload, *, progress=None):
        with self._lock:
            if self._started:
                return {"ok": False, "errorCode": "invalid-input",
                        "reason": "A file session can run only once"}
            self._started = True
        # The host, unlike the CLI, may do work in a background thread. The
        # owner uses start_new_session without any Python preexec_fn here.
        core.set_threaded()
        try:
            with core.bind_scope(self._scope), core.bind_progress(progress):
                core.check_cancelled()
                request = validate(payload)
                return engine.execute(request)
        except core.Cancelled:
            return {"ok": False, "cancelled": True,
                    "errorCode": "timeout" if self._scope.reason == "timeout" else "cancelled",
                    "reason": "Stopped after the time limit" if self._scope.reason == "timeout" else "Canceled"}
        except core.ToolError as error:
            return {"ok": False, "errorCode": error.reason if error.reason in _ERROR_CODES else "io",
                    "reason": str(error)[:300] or "Local file operation failed"}
        except (ValueError, TypeError, UnicodeError, RecursionError):
            return {"ok": False, "errorCode": "invalid-input", "reason": "Invalid file tool request"}
        except OSError:
            return {"ok": False, "errorCode": "io", "reason": "Local file operation failed"}
