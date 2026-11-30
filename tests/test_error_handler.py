import unittest
import sys
import os
import asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from bomber.error_handler import safe_async, asyncio_exception_handler

class TestErrorHandler(unittest.TestCase):
    def tearDown(self):
        from bomber.error_handler import ERROR_LOG_FILE
        if os.path.exists(ERROR_LOG_FILE):
            try:
                os.remove(ERROR_LOG_FILE)
            except OSError:
                pass

    def test_safe_async_decorator_success(self):
        async def sample_func():
            return "success"
        
        wrapped = safe_async(fallback_value="fallback")(sample_func)
        loop = asyncio.get_event_loop()
        result = loop.run_until_complete(wrapped())
        self.assertEqual(result, "success")

    def test_safe_async_decorator_exception(self):
        async def failing_func():
            raise ValueError("test error")
        
        wrapped = safe_async(fallback_value="fallback")(failing_func)
        loop = asyncio.get_event_loop()
        result = loop.run_until_complete(wrapped())
        self.assertEqual(result, "fallback")

    def test_asyncio_exception_handler(self):
        # Test exception handler doesn't crash on valid context
        loop = asyncio.get_event_loop()
        try:
            raise RuntimeError("loop error")
        except RuntimeError as e:
            context = {'message': 'test context', 'exception': e}
            asyncio_exception_handler(loop, context)

if __name__ == '__main__':
    unittest.main()
