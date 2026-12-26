import unittest
import secrets

from unittest.mock import patch

from web_app import app, AUTH_COOKIE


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

TEST_TICKET = (
    "22222222-2222-4222-8222-222222222222"
)


class TestWebManagerRoutes(unittest.TestCase):

    def start_patch(self, target, **kwargs):

        patcher = patch(target, **kwargs)

        mock = patcher.start()

        self.addCleanup(patcher.stop)

        return mock

    def setUp(self):

        self.config_patch = patch.dict(
            app.config,
            {"TESTING": True}
        )

        self.config_patch.start()

        self.addCleanup(
            self.config_patch.stop
        )

        self.client = app.test_client()

        self.user = MANAGER.copy()

        self.token = "A" * 43

        self.csrf = secrets.token_urlsafe(32)

        self.authenticated = True

        # Mock session validation
        self.start_patch(
            "session_context.validate_session",
            side_effect=self.validate_test_session
        )

        self.client.set_cookie(
            AUTH_COOKIE,
            self.token
        )

        with self.client.session_transaction() as session:

            session["csrf_token"] = self.csrf

        # Prevent test audit events entering live database
        self.mock_audit = self.start_patch(
            "web_workspace.record_request_event",
            return_value="test-audit-event"
        )

        # Mock authorized team retrieval
        self.mock_team = self.start_patch(
            "web_workspace.load_team_requests",
            return_value={
                "ok": True,
                "employee_id": "EMP001",
                "employee_name": "Alex",
                "total_requests": 1,
                "counts": {
                    "pending": 1,
                    "approved": 0,
                    "rejected": 0
                },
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

        # Mock review preview
        self.mock_begin = self.start_patch(
            "web_workspace.begin_review",
            return_value={
                "ok": True,
                "stage": "preview",
                "ticket": TEST_TICKET,
                "preview": {
                    "ok": True,
                    "reviewer_id": "EMP003",
                    "request_id": TEST_REQUEST_ID,
                    "employee_id": "EMP001",
                    "employee_name": "Alex",
                    "leave_type": "annual",
                    "start_date": "2027-01-12",
                    "end_date": "2027-01-12",
                    "requested_days": 1,
                    "current_status": "pending",
                    "decision": "approve",
                    "balance_before": 4,
                    "balance_after": 3
                }
            }
        )

        # Mock completed manager decision
        self.mock_finish = self.start_patch(
            "web_workspace.finish_review",
            return_value={
                "ok": True,
                "stage": "finished",
                "request_id": TEST_REQUEST_ID,
                "employee_name": "Alex",
                "status": "approved",
                "remaining_balance": 3,
                "message": "Leave application approved."
            }
        )

    def validate_test_session(self, token):

        if (
            self.authenticated
            and token == self.token
        ):

            return self.user.copy()

        return None

    # Test 1: Unauthenticated manager routes
    def test_01_unauthenticated_access(self):

        self.authenticated = False

        response = self.client.get("/manager")

        self.assertEqual(
            response.status_code,
            302
        )

        self.assertIn(
            "/login",
            response.headers["Location"]
        )

        self.mock_team.assert_not_called()

    # Test 2: Employee cannot access manager routes
    def test_02_employee_denied(self):

        self.user = EMPLOYEE.copy()

        response = self.client.get("/manager")

        self.assertEqual(
            response.status_code,
            403
        )

        for path in (
            "/manager",
            "/manager/review",
            "/manager/review/confirm"
        ):

            response = self.client.post(
                path,
                data={
                    "csrf_token": self.csrf,
                    "employee_id": "EMP002",
                    "request_id": TEST_REQUEST_ID,
                    "decision": "approve",
                    "ticket": TEST_TICKET,
                    "action": "confirm"
                }
            )

            self.assertEqual(
                response.status_code,
                403
            )

        self.mock_team.assert_not_called()

        self.mock_begin.assert_not_called()

        self.mock_finish.assert_not_called()

        self.mock_audit.assert_any_call(
            EMPLOYEE,
            "LEAVE_TRACK",
            "denied",
            "access_denied"
        )

    # Test 3: HR cannot access manager workspace
    def test_03_hr_denied(self):

        self.user = HR.copy()

        response = self.client.get("/manager")

        self.assertEqual(
            response.status_code,
            403
        )

        self.mock_team.assert_not_called()

    # Test 4: Authorized manager dashboard
    def test_04_manager_dashboard(self):

        response = self.client.get("/manager")

        self.assertEqual(
            response.status_code,
            200
        )

        self.assertIn(
            b"Search team member",
            response.data
        )

        self.assertIn(
            b"Manager Workspace",
            response.data
        )

        self.mock_team.assert_not_called()

    # Test 5: Search requires CSRF
    def test_05_search_requires_csrf(self):

        response = self.client.post(
            "/manager",
            data={
                "employee_id": "EMP001"
            }
        )

        self.assertEqual(
            response.status_code,
            400
        )

        self.mock_team.assert_not_called()

    # Test 6: Authorized team search
    def test_06_team_search(self):

        response = self.client.post(
            "/manager",
            data={
                "csrf_token": self.csrf,
                "employee_id": "EMP001",
                "user_id": "EMP004"
            }
        )

        self.assertEqual(
            response.status_code,
            200
        )

        self.assertIn(
            b"Alex",
            response.data
        )

        self.assertIn(
            b"Approve",
            response.data
        )

        self.mock_team.assert_called_once_with(
            "EMP001"
        )

    # Test 7: Review preview requires CSRF
    def test_07_preview_requires_csrf(self):

        response = self.client.post(
            "/manager/review",
            data={
                "request_id": TEST_REQUEST_ID,
                "decision": "approve"
            }
        )

        self.assertEqual(
            response.status_code,
            400
        )

        self.mock_begin.assert_not_called()

    # Test 8: Manager review preview
    def test_08_review_preview(self):

        response = self.client.post(
            "/manager/review",
            data={
                "csrf_token": self.csrf,
                "request_id": TEST_REQUEST_ID,
                "decision": "approve",
                "reviewer_id": "EMP004",
                "balance_after": "999"
            }
        )

        self.assertEqual(
            response.status_code,
            200
        )

        self.assertIn(
            b"Awaiting manager confirmation",
            response.data
        )

        self.mock_begin.assert_called_once_with(
            TEST_REQUEST_ID,
            "approve"
        )

        self.mock_finish.assert_not_called()

    # Test 9: Review endpoints require POST
    def test_09_review_requires_post(self):

        for path in (
            "/manager/review",
            "/manager/review/confirm"
        ):

            response = self.client.get(path)

            self.assertEqual(
                response.status_code,
                405
            )

        self.mock_begin.assert_not_called()

        self.mock_finish.assert_not_called()

    # Test 10: Confirmation requires CSRF
    def test_10_confirmation_requires_csrf(self):

        response = self.client.post(
            "/manager/review/confirm",
            data={
                "ticket": TEST_TICKET,
                "action": "confirm"
            }
        )

        self.assertEqual(
            response.status_code,
            400
        )

        self.mock_finish.assert_not_called()

    # Test 11: Confirm sends only ticket and action
    def test_11_confirm_decision(self):

        response = self.client.post(
            "/manager/review/confirm",
            data={
                "csrf_token": self.csrf,
                "ticket": TEST_TICKET,
                "action": "confirm",
                "employee_id": "EMP002",
                "decision": "reject",
                "balance_after": "999"
            }
        )

        self.assertEqual(
            response.status_code,
            200
        )

        self.assertIn(
            b"Manager decision completed",
            response.data
        )

        self.mock_finish.assert_called_once_with(
            TEST_TICKET,
            "confirm"
        )

    # Test 12: Cancel manager decision
    def test_12_cancel_review(self):

        self.mock_finish.return_value = {
            "ok": False,
            "stage": "finished",
            "message": "Manager review cancelled."
        }

        response = self.client.post(
            "/manager/review/confirm",
            data={
                "csrf_token": self.csrf,
                "ticket": TEST_TICKET,
                "action": "cancel"
            }
        )

        self.assertEqual(
            response.status_code,
            200
        )

        self.assertIn(
            b"Manager review cancelled.",
            response.data
        )

        self.mock_finish.assert_called_once_with(
            TEST_TICKET,
            "cancel"
        )

    # Test 13: Session expires after operation
    def test_13_session_expiration(self):

        def expire_session(ticket, action):

            self.authenticated = False

            return {
                "ok": True,
                "message": "Private test result"
            }

        self.mock_finish.side_effect = expire_session

        response = self.client.post(
            "/manager/review/confirm",
            data={
                "csrf_token": self.csrf,
                "ticket": TEST_TICKET,
                "action": "confirm"
            }
        )

        self.assertEqual(
            response.status_code,
            302
        )

        self.assertNotIn(
            b"Private test result",
            response.data
        )

        self.assertIn(
            "/login",
            response.headers["Location"]
        )

    # Test 14: Final audit warning displayed
    def test_14_audit_warning(self):

        self.mock_finish.return_value[
            "request_audit_warning"
        ] = "Final request audit could not be recorded."

        response = self.client.post(
            "/manager/review/confirm",
            data={
                "csrf_token": self.csrf,
                "ticket": TEST_TICKET,
                "action": "confirm"
            }
        )

        self.assertEqual(
            response.status_code,
            200
        )

        self.assertIn(
            b"Final request audit could not be recorded.",
            response.data
        )

        self.assertIn(
            b"Manager decision completed",
            response.data
        )


if __name__ == "__main__":

    unittest.main(verbosity=2)