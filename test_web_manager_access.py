import unittest

from unittest.mock import patch

from web_manager import load_team_requests

from web_services import (
    AUTH_ERROR,
    AUDIT_ERROR
)


MANAGER = {
    "employee_id": "EMP003",
    "name": "Priya",
    "role": "manager"
}

EMPLOYEE = {
    "employee_id": "EMP001",
    "name": "Alex",
    "role": "employee"
}

HR = {
    "employee_id": "EMP004",
    "name": "Arjun",
    "role": "hr"
}

TEST_REQUEST_ID = (
    "11111111-1111-4111-8111-111111111111"
)


class TestWebManagerAccess(unittest.TestCase):

    def start_patch(self, target, **kwargs):

        patcher = patch(target, **kwargs)

        mock = patcher.start()

        self.addCleanup(patcher.stop)

        return mock

    def setUp(self):

        self.mock_user = self.start_patch(
            "web_services.get_active_user",
            return_value=MANAGER.copy()
        )

        self.mock_audit = self.start_patch(
            "web_services.record_request_event",
            return_value="test-event-id"
        )

        self.mock_manager_audit = self.start_patch(
            "web_manager.record_request_event",
            return_value="manager-event-id"
        )

        self.start_patch(
            "web_services.audit_logger.record",
            return_value="anonymous-event-id"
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
            "web_manager.get_leave_requests_via_mcp",
            return_value={
                "ok": True,
                "employee_id": "EMP001",
                "employee_name": "Alex",
                "total_requests": 1,
                "requests": [
                    {
                        "request_id": TEST_REQUEST_ID,
                        "leave_type": "annual",
                        "start_date": "2027-01-12",
                        "end_date": "2027-01-12",
                        "days": 1,
                        "status": "pending"
                    }
                ]
            }
        )

    # Test 1: Authorized manager retrieves team records
    def test_01_manager_retrieval(self):

        result = load_team_requests("EMP001")

        self.assertTrue(result["ok"])

        self.assertEqual(
            result["employee_name"],
            "Alex"
        )

        self.assertEqual(
            result["counts"]["pending"],
            1
        )

    # Test 2: Correct actor and target passed to MCP
    def test_02_actor_target_identity(self):

        load_team_requests("EMP001")

        self.mock_mcp.assert_called_once_with(
            user_id="EMP003",
            target_id="EMP001"
        )

    # Test 3: Regular employee denied
    def test_03_employee_denied(self):

        self.mock_user.return_value = EMPLOYEE.copy()

        result = load_team_requests("EMP002")

        self.assertFalse(result["ok"])

        self.assertIn(
            "Manager role required",
            result["message"]
        )

        self.mock_mcp.assert_not_called()

        self.mock_manager_audit.assert_called_once_with(
            EMPLOYEE,
            "LEAVE_TRACK",
            "denied",
            "access_denied"
        )

    # Test 4: HR denied from manager workspace
    def test_04_hr_denied(self):

        self.mock_user.return_value = HR.copy()

        result = load_team_requests("EMP001")

        self.assertFalse(result["ok"])

        self.mock_mcp.assert_not_called()

    # Test 5: Missing session
    def test_05_missing_session(self):

        self.mock_user.return_value = None

        result = load_team_requests("EMP001")

        self.assertFalse(result["ok"])

        self.assertEqual(
            result["message"],
            AUTH_ERROR
        )

        self.mock_mcp.assert_not_called()

    # Test 6: Manager cannot use team page for own records
    def test_06_own_requests_denied(self):

        result = load_team_requests("EMP003")

        self.assertFalse(result["ok"])

        self.mock_mcp.assert_not_called()

    # Test 7: Invalid employee identifier
    def test_07_invalid_identifier(self):

        for value in (
            "",
            "invalid",
            None
        ):

            with self.subTest(value=value):

                result = load_team_requests(value)

                self.assertFalse(result["ok"])

        self.mock_mcp.assert_not_called()

    # Test 8: Employee ID normalization
    def test_08_identifier_normalization(self):

        result = load_team_requests(" emp001 ")

        self.assertTrue(result["ok"])

        self.mock_mcp.assert_called_once_with(
            user_id="EMP003",
            target_id="EMP001"
        )

    # Test 9: Employee outside assigned team
    def test_09_outside_team_denied(self):

        self.mock_mcp.return_value = {
            "ok": False,
            "error": "Access denied."
        }

        result = load_team_requests("EMP005")

        self.assertFalse(result["ok"])

        self.assertNotIn(
            "requests",
            result
        )

    # Test 10: Unexpected response identity
    def test_10_response_identity_mismatch(self):

        self.mock_mcp.return_value["employee_id"] = (
            "EMP002"
        )

        result = load_team_requests("EMP001")

        self.assertFalse(result["ok"])

        self.assertNotIn(
            "requests",
            result
        )

    # Test 11: Invalid employee name
    def test_11_invalid_employee_information(self):

        self.mock_mcp.return_value["employee_name"] = None

        result = load_team_requests("EMP001")

        self.assertFalse(result["ok"])

    # Test 12: Final audit failure blocks disclosure
    def test_12_audit_failure(self):

        self.mock_audit.side_effect = [
            "request-event",
            "rate-event",
            "guardrail-event",
            None
        ]

        result = load_team_requests("EMP001")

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