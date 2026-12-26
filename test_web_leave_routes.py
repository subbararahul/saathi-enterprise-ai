import unittest
import secrets

from unittest.mock import patch

from web_app import app, AUTH_COOKIE


TEST_USER = {
    "employee_id": "EMP001",
    "name": "Alex",
    "role": "employee"
}

TEST_TICKET = (
    "11111111-1111-4111-8111-111111111111"
)

TEST_REQUEST_ID = (
    "22222222-2222-4222-8222-222222222222"
)


class TestWebLeaveRoutes(unittest.TestCase):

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

        self.token = "A" * 43

        self.csrf = secrets.token_urlsafe(32)

        self.authenticated = True

        # Simulate authenticated session validation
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

        # Mock preparation operation
        self.mock_begin = self.start_patch(
            "web_workspace.begin_leave",
            return_value={
                "ok": True,
                "stage": "preview",
                "ticket": TEST_TICKET,
                "preview": {
                    "ok": True,
                    "employee_id": "EMP001",
                    "employee_name": "Alex",
                    "leave_type": "annual",
                    "start_date": "2027-01-12",
                    "end_date": "2027-01-12",
                    "requested_days": 1,
                    "available_balance": 4,
                    "balance_after_approval": 3
                }
            }
        )

        # Mock confirmation operation
        self.mock_finish = self.start_patch(
            "web_workspace.finish_leave",
            return_value={
                "ok": True,
                "stage": "finished",
                "request_id": TEST_REQUEST_ID,
                "status": "pending",
                "message": (
                    "Leave submitted for manager approval."
                )
            }
        )

        # Mock tracking operation
        self.mock_requests = self.start_patch(
            "web_workspace.load_leave_requests",
            return_value={
                "ok": True,
                "employee_id": "EMP001",
                "employee_name": "Alex",
                "total_requests": 0,
                "requests": [],
                "counts": {
                    "pending": 0,
                    "approved": 0,
                    "rejected": 0
                }
            }
        )

    def validate_test_session(self, token):

        if (
            self.authenticated
            and token == self.token
        ):

            return TEST_USER.copy()

        return None

    # Test 1: Unauthenticated pages rejected
    def test_01_unauthenticated_pages(self):

        self.authenticated = False

        for path in (
            "/leave",
            "/requests"
        ):

            response = self.client.get(path)

            self.assertEqual(
                response.status_code,
                302
            )

            self.assertIn(
                "/login",
                response.headers["Location"]
            )

        self.mock_requests.assert_not_called()

    # Test 2: Leave form loads
    def test_02_leave_form(self):

        response = self.client.get("/leave")

        self.assertEqual(
            response.status_code,
            200
        )

        self.assertIn(
            b"Review application",
            response.data
        )

        self.mock_begin.assert_not_called()

    # Test 3: Preview requires CSRF
    def test_03_preview_requires_csrf(self):

        response = self.client.post(
            "/leave",
            data={
                "leave_type": "annual",
                "start_date": "2027-01-12",
                "end_date": "2027-01-12"
            }
        )

        self.assertEqual(
            response.status_code,
            400
        )

        self.mock_begin.assert_not_called()

    # Test 4: Successful preview
    def test_04_preview(self):

        response = self.client.post(
            "/leave",
            data={
                "csrf_token": self.csrf,
                "leave_type": "annual",
                "start_date": "2027-01-12",
                "end_date": "2027-01-12",
                "employee_id": "EMP002"
            }
        )

        self.assertEqual(
            response.status_code,
            200
        )

        self.assertIn(
            b"Awaiting confirmation",
            response.data
        )

        self.mock_begin.assert_called_once_with(
            "annual",
            "2027-01-12",
            "2027-01-12"
        )

    # Test 5: GET confirmation not allowed
    def test_05_confirmation_requires_post(self):

        response = self.client.get(
            "/leave/confirm"
        )

        self.assertEqual(
            response.status_code,
            405
        )

        self.mock_finish.assert_not_called()

    # Test 6: Confirmation requires CSRF
    def test_06_confirmation_requires_csrf(self):

        response = self.client.post(
            "/leave/confirm",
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

    # Test 7: Confirm uses ticket and action only
    def test_07_confirmation(self):

        response = self.client.post(
            "/leave/confirm",
            data={
                "csrf_token": self.csrf,
                "ticket": TEST_TICKET,
                "action": "confirm",
                "employee_id": "EMP002",
                "available_balance": "999"
            }
        )

        self.assertEqual(
            response.status_code,
            200
        )

        self.assertIn(
            b"Application submitted",
            response.data
        )

        self.mock_finish.assert_called_once_with(
            TEST_TICKET,
            "confirm"
        )

    # Test 8: Cancel application
    def test_08_cancellation(self):

        self.mock_finish.return_value = {
            "ok": False,
            "stage": "finished",
            "message": "Application cancelled."
        }

        response = self.client.post(
            "/leave/confirm",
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
            b"Application cancelled.",
            response.data
        )

        self.mock_finish.assert_called_once_with(
            TEST_TICKET,
            "cancel"
        )

    # Test 9: Tracking ignores forged employee ID
    def test_09_tracking_identity(self):

        response = self.client.get(
            "/requests?employee_id=EMP002"
        )

        self.assertEqual(
            response.status_code,
            200
        )

        self.assertIn(
            b"My leave requests",
            response.data
        )

        self.mock_requests.assert_called_once_with()

    # Test 10: Expired session prevents disclosure
    def test_10_session_expiration(self):

        def expire_session():

            self.authenticated = False

            return {
                "ok": True,
                "message": "Sensitive test result"
            }

        self.mock_requests.side_effect = (
            expire_session
        )

        response = self.client.get(
            "/requests"
        )

        self.assertEqual(
            response.status_code,
            302
        )

        self.assertNotIn(
            b"Sensitive test result",
            response.data
        )

        self.assertIn(
            "/login",
            response.headers["Location"]
        )


if __name__ == "__main__":

    unittest.main(verbosity=2)