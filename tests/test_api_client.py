import unittest
import sys
import os
import asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from bomber.api_client import AsyncBomber

class TestApiClient(unittest.TestCase):
    def setUp(self):
        self.created_files = []

    def tearDown(self):
        for f in self.created_files:
            if os.path.exists(f):
                try:
                    os.remove(f)
                except OSError:
                    pass

    def test_async_bomber_init(self):
        bomber = AsyncBomber(target="01712345678", limit=10, mode="sms", concurrency=20)
        if hasattr(bomber, 'log_file'):
            self.created_files.append(bomber.log_file)
        self.assertEqual(bomber.target, "01712345678")
        self.assertEqual(bomber.limit, 10)
        self.assertEqual(bomber.mode, "sms")
        self.assertEqual(bomber.sent, 0)
        self.assertEqual(bomber.failed, 0)
        self.assertTrue(bomber.running)

    def test_async_bomber_sanitization(self):
        bomber = AsyncBomber(target="  01712345678;DROP TABLE;  ", limit=5)
        if hasattr(bomber, 'log_file'):
            self.created_files.append(bomber.log_file)
        self.assertEqual(bomber.target, "01712345678DROPTABLE")

if __name__ == '__main__':
    unittest.main()
