import logging
import sys


def setup_global_exception_handler() -> None:
    """Install a top-level handler without swallowing Ctrl+C."""
    def _excepthook(exc_type, exc_value, exc_traceback):
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_traceback)
            return

        try:
            logging.critical(
                "Unhandled exception",
                exc_info=(exc_type, exc_value, exc_traceback),
            )
        except Exception:
            # Last-resort fallback if logging itself is unavailable.
            sys.__excepthook__(exc_type, exc_value, exc_traceback)

    sys.excepthook = _excepthook
