import logging
import traceback
import sys
import asyncio
from datetime import datetime
from functools import wraps

ERROR_LOG_FILE = "error_session_log.txt"

def setup_global_exception_handler():
    """Configures global asyncio exception handler for unhandled tasks and promises."""
    loop = asyncio.get_event_loop()
    loop.set_exception_handler(asyncio_exception_handler)

def asyncio_exception_handler(loop, context):
    """Handles unhandled exceptions in asyncio event loop."""
    exception = context.get('exception')
    message = context.get('message', 'Unhandled exception in event loop')
    
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    log_entry = f"[{timestamp}] ERROR: {message}\n"
    if exception:
        log_entry += f"Exception Type: {type(exception).__name__}: {exception}\n"
        log_entry += "".join(traceback.format_exception(type(exception), exception, exception.__traceback__))
    log_entry += "-" * 60 + "\n"

    try:
        with open(ERROR_LOG_FILE, "a") as f:
            f.write(log_entry)
    except Exception as e:
        sys.stderr.write(f"Failed to write to error log: {e}\n")

    logging.error(f"[!] Unhandled Async Exception: {message} ({exception})")

def safe_async(fallback_value=None):
    """Decorator to wrap async functions with a central error handling wrapper."""
    def decorator(func):
        @wraps(func)
        async def wrapper(*args, **kwargs):
            try:
                return await func(*args, **kwargs)
            except Exception as e:
                timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                tb = traceback.format_exc()
                log_entry = f"[{timestamp}] EXCEPTION in {func.__name__}: {e}\n{tb}\n" + "-" * 60 + "\n"
                
                try:
                    with open(ERROR_LOG_FILE, "a") as f:
                        f.write(log_entry)
                except Exception:
                    pass
                
                logging.debug(f"Caught exception in {func.__name__}: {e}")
                return fallback_value
        return wrapper
    return decorator
