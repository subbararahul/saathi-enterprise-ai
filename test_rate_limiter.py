import unittest

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor

from rate_limiter import (
    RequestRateLimiter,
    check_authenticated_request
)


class TestRateLimiter(unittest.TestCase):

    def setUp(self):

        self.temp_dir = TemporaryDirectory()

        self.addCleanup(self.temp_dir.cleanup)

        self.db_path = (
            Path(self.temp_dir.name) / "test_rate_limits.db"
        )

        self.limiter = RequestRateLimiter(
            db_path=self.db_path,
            limit=3,
            window_seconds=60
        )

    def test_01_requests_within_limit(self):

        for _ in range(3):

            result = self.limiter.consume("EMP001")

            self.assertTrue(result["ok"])

        self.assertEqual(result["remaining"], 0)

    def test_02_excess_request_blocked(self):

        for _ in range(3):
            self.limiter.consume("EMP001")

        result = self.limiter.consume("EMP001")

        self.assertFalse(result["ok"])

        self.assertEqual(
            result["reason"],
            "rate_limit_exceeded"
        )

        self.assertGreater(
            result["retry_after_seconds"],
            0
        )

    def test_03_independent_employee_limits(self):

        for _ in range(3):
            self.limiter.consume("EMP001")

        result = self.limiter.consume("EMP003")

        self.assertTrue(result["ok"])

    def test_04_window_expiration(self):

        with patch(
            "rate_limiter.time.time",
            return_value=1000
        ):

            for _ in range(3):
                self.limiter.consume("EMP001")

            result = self.limiter.consume("EMP001")

            self.assertFalse(result["ok"])

        with patch(
            "rate_limiter.time.time",
            return_value=1061
        ):

            result = self.limiter.consume("EMP001")

            self.assertTrue(result["ok"])

    def test_05_persistent_limits(self):

        for _ in range(3):
            self.limiter.consume("EMP001")

        restarted_limiter = RequestRateLimiter(
            db_path=self.db_path,
            limit=3,
            window_seconds=60
        )

        result = restarted_limiter.consume("EMP001")

        self.assertFalse(result["ok"])

    def test_06_blocked_requests_do_not_extend_window(self):

        with patch(
            "rate_limiter.time.time",
            return_value=1000
        ):

            for _ in range(3):
                self.limiter.consume("EMP001")

        with patch(
            "rate_limiter.time.time",
            return_value=1059
        ):

            result = self.limiter.consume("EMP001")

            self.assertFalse(result["ok"])

        with patch(
            "rate_limiter.time.time",
            return_value=1060
        ):

            result = self.limiter.consume("EMP001")

            self.assertTrue(result["ok"])

    def test_07_unauthenticated_request(self):

        with patch(
            "rate_limiter.get_active_user",
            return_value=None
        ):

            result = check_authenticated_request()

            self.assertFalse(result["ok"])

            self.assertEqual(
                result["reason"],
                "unauthenticated"
            )

    def test_08_authenticated_identity(self):

        user = {
            "employee_id": "EMP001",
            "name": "Alex",
            "role": "employee"
        }

        with patch(
            "rate_limiter.get_active_user",
            return_value=user
        ):

            with patch(
                "rate_limiter.request_limiter",
                self.limiter
            ):

                result = check_authenticated_request()

                self.assertTrue(result["ok"])

                self.assertEqual(
                    result["remaining"],
                    2
                )

    def test_09_database_failure(self):

        broken_limiter = RequestRateLimiter(
            db_path=Path(self.temp_dir.name)
        )

        result = broken_limiter.consume("EMP001")

        self.assertFalse(result["ok"])

        self.assertEqual(
            result["reason"],
            "rate_limit_unavailable"
        )

    def test_10_concurrent_requests(self):

        with ThreadPoolExecutor(
            max_workers=8
        ) as executor:

            results = list(
                executor.map(
                    self.limiter.consume,
                    ["EMP001"] * 8
                )
            )

        accepted = sum(
            result["ok"]
            for result in results
        )

        self.assertEqual(accepted, 3)


if __name__ == "__main__":

    unittest.main(verbosity=2)