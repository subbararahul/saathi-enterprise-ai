import unittest

from copy import deepcopy
from unittest.mock import patch

from web_requests import (
    load_leave_requests,
    validate_leave_record
)

from web_services import (
    AUTH_ERROR,
    AUDIT_ERROR
)


TEST_USER = {
    "employee_id": "EMP001",
    "name": "Alex",
    "role": "employee"
}


TEST_RECORDS = [
    {
        "request_id": "11111111-1111-4111-8111-111111111111",
        "leave_type": "annual",
        "start_date": "2027-01-12",
        "end_date": "2027-01-12",
        "days": 1,
        "status": "pending"
    },
    {
        "request_id": "22222222-2222-4222-8222-222222222222",
        "leave_type": "annual",
        "start_date": "2027-01-11",
        "end_date": "2027-01-11",
        "days": 1,
        "status": "approved"
    },
    {
        "request_id": "33333333-3333-4333-8333-333333333333",
        "leave_type": "annual",
        "start_date": "2027-01-04",
        "end_date": "2027-01-05",
        "days": 2,
        "status": "rejected"
    }
]


class TestWebRequests(unittest.TestCase):

    def start_patch(self, target, **kwargs):

        patcher = patch(target, **kwargs)

        mock = patcher.start()

        self.addCleanup(patcher.stop)

        return mock

    def setUp(self):

        self.mock_user = self.start_patch(
            "web_services.get_active_user",
            return_value=TEST_USER.copy()
        )

        self.mock_audit = self.start_patch(
            "web_services.record_request_event",
            return_value="test-event-id"
        )

        self.start_patch(
            "web_services.audit_logger.record",
            return_value="test-anonymous-event"
        )

        self.mock_rate = self.start_patch(
            "web_services.check_authenticated_request",
            return_value={
                "ok": True,
                "remaining": 9
            }
        )

        self.start_patch(
            "web_services.check_user_input",
            return_value={
                "ok": True,
                "reason": "allowed"
            }
        )

        self.mock_mcp = self.start_patch(
            "web_requests.get_leave_requests_via_mcp",
            return_value={
                "ok": True,
                "employee_id": "EMP001",
                "employee_name": "Alex",
                "total_requests": 3,
                "requests": deepcopy(TEST_RECORDS)
            }
        )

    # Test 1: Successful request retrieval
    def test_01_successful_retrieval(self):

        result = load_leave_requests()

        self.assertTrue(result["ok"])

        self.assertEqual(
            result["total_requests"],
            3
        )

    # Test 2: Correct status counts
    def test_02_status_summary(self):

        result = load_leave_requests()

        self.assertEqual(
            result["counts"],
            {
                "pending": 1,
                "approved": 1,
                "rejected": 1
            }
        )

    # Test 3: Authenticated employee used by MCP
    def test_03_authenticated_identity(self):

        load_leave_requests()

        self.mock_mcp.assert_called_once_with(
            user_id="EMP001",
            target_id="EMP001"
        )

    # Test 4: Employee has no applications
    def test_04_empty_history(self):

        self.mock_mcp.return_value = {
            "ok": True,
            "employee_id": "EMP001",
            "total_requests": 0,
            "requests": []
        }

        result = load_leave_requests()

        self.assertTrue(result["ok"])

        self.assertEqual(
            result["requests"],
            []
        )

        self.assertEqual(
            result["counts"],
            {
                "pending": 0,
                "approved": 0,
                "rejected": 0
            }
        )

    # Test 5: Another employee's response rejected
    def test_05_identity_mismatch(self):

        self.mock_mcp.return_value["employee_id"] = (
            "EMP002"
        )

        result = load_leave_requests()

        self.assertFalse(result["ok"])

        self.assertNotIn(
            "requests",
            result
        )

    # Test 6: Invalid total count rejected
    def test_06_invalid_count(self):

        self.mock_mcp.return_value["total_requests"] = 99

        result = load_leave_requests()

        self.assertFalse(result["ok"])

    # Test 7: Invalid individual records rejected
    def test_07_invalid_records(self):

        invalid_fields = [
            ("request_id", "invalid-id"),
            ("leave_type", "unknown"),
            ("start_date", "2027-02-30"),
            ("end_date", "2027-01-01"),
            ("days", -1),
            ("days", True),
            ("status", "unknown")
        ]

        for field, value in invalid_fields:

            with self.subTest(
                field=field,
                value=value
            ):

                record = deepcopy(TEST_RECORDS[0])

                record[field] = value

                self.assertFalse(
                    validate_leave_record(record)
                )

    # Test 8: Duplicate request IDs rejected
    def test_08_duplicate_records(self):

        record = deepcopy(TEST_RECORDS[0])

        self.mock_mcp.return_value = {
            "ok": True,
            "employee_id": "EMP001",
            "total_requests": 2,
            "requests": [
                record,
                deepcopy(record)
            ]
        }

        result = load_leave_requests()

        self.assertFalse(result["ok"])

        self.assertNotIn(
            "requests",
            result
        )

    # Test 9: Missing authentication
    def test_09_missing_session(self):

        self.mock_user.return_value = None

        result = load_leave_requests()

        self.assertFalse(result["ok"])

        self.assertEqual(
            result["message"],
            AUTH_ERROR
        )

        self.mock_mcp.assert_not_called()

    # Test 10: MCP access denied
    def test_10_mcp_access_denied(self):

        self.mock_mcp.return_value = {
            "ok": False,
            "error": "Access denied."
        }

        result = load_leave_requests()

        self.assertFalse(result["ok"])

        self.assertNotIn(
            "requests",
            result
        )

    # Test 11: Rate-limited retrieval
    def test_11_rate_limit(self):

        self.mock_rate.return_value = {
            "ok": False,
            "reason": "rate_limit_exceeded",
            "retry_after_seconds": 30
        }

        result = load_leave_requests()

        self.assertFalse(result["ok"])

        self.mock_mcp.assert_not_called()

    # Test 12: Final audit failure
    def test_12_audit_failure(self):

        self.mock_audit.side_effect = [
            "event-one",
            "event-two",
            "event-three",
            None
        ]

        result = load_leave_requests()

        self.assertFalse(result["ok"])

        self.assertEqual(
            result["message"],
            AUDIT_ERROR
        )

        self.assertNotIn(
            "requests",
            result
        )


if __name__ == "__main__":

    unittest.main(verbosity=2)