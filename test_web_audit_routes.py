
import secrets
import unittest

from unittest.mock import patch

from web_app import app, AUTH_COOKIE

from audit_logger import ALLOWED_OUTCOMES


TRACE_ID = "ff5bb131-5244-4855-a09a-e115f72e3aa4"

REQUEST_ID = "3768eedb-80bc-414a-984e-e77ecccd8abf"


# Test identities
EMPLOYEE = {
    "employee_id": "EMP001",
    "name": "Alex",
    "role": "employee"
}

MANAGER = {
    "employee_id": "EMP003",
    "name": "Priya",
    "role": "manager"
}

HR = {
    "employee_id": "EMP004",
    "name": "Arjun",
    "role": "hr"
}

UNLISTED_HR = {
    "employee_id": "EMP099",
    "name": "Test HR",
    "role": "hr"
}


# Simulated audit event
def make_event():

    return {
        "timestamp": "2026-12-25T15:47:41.872+00:00",
        "trace_id": TRACE_ID,
        "event_type": "LEAVE_REVIEW",
        "outcome": "success",
        "actor_id": "EMP003",
        "actor_role": "manager",
        "subject_id": "EMP001",
        "resource_id": REQUEST_ID,
        "reason": "review_approved"
    }


# Simulated validated audit report
def make_report(
    mode="summary",
    value="",
    empty=False
):

    events = [] if empty else [make_event()]

    summary = None

    if mode == "summary":

        summary = {
            outcome: 0
            for outcome in ALLOWED_OUTCOMES
        }

        summary["success"] = len(events)

    return {
        "ok": True,
        "mode": mode,
        "value": value,
        "summary": summary,
        "total_events": len(events),
        "incident_events": 0,
        "events": events,
        "truncated": False,
        "remaining": 9
    }


class TestWebAuditRoutes(unittest.TestCase):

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

        self.user = HR.copy()

        self.authenticated = True

        self.token = "A" * 43

        self.csrf = secrets.token_urlsafe(32)

        # Simulate authenticated session validation
        self.session_patch = patch(
            "session_context.validate_session",
            side_effect=self.validate_session
        )

        self.session_patch.start()

        self.addCleanup(
            self.session_patch.stop
        )

        # Mock the audit reporting service
        self.report_patch = patch(
            "web_audit_routes.load_audit_report",
            return_value=make_report()
        )

        self.mock_report = self.report_patch.start()

        self.addCleanup(
            self.report_patch.stop
        )

        # Prevent test events entering the real audit database
        self.audit_patch = patch(
            "web_audit_routes.record_audit_access",
            return_value="test-audit-event"
        )

        self.mock_audit = self.audit_patch.start()

        self.addCleanup(
            self.audit_patch.stop
        )

        # Add simulated authentication cookie
        self.client.set_cookie(
            AUTH_COOKIE,
            self.token
        )

        # Add valid CSRF state
        with self.client.session_transaction() as state:

            state["csrf_token"] = self.csrf


    def validate_session(self, token):

        if (
            self.authenticated
            and token == self.token
        ):

            return self.user.copy()

        return None


    def post_audit(self, mode, value=""):

        return self.client.post(
            "/audit",
            data={
                "mode": mode,
                "value": value,
                "csrf_token": self.csrf
            }
        )


    # 1. Unauthenticated request
    def test_01_unauthenticated_access(self):

        self.authenticated = False

        response = self.client.get("/audit")

        self.assertEqual(response.status_code, 302)

        self.assertTrue(
            response.headers["Location"].endswith("/login")
        )

        self.mock_report.assert_not_called()


    # 2. Employee cannot access Security Centre
    def test_02_employee_denied(self):

        self.user = EMPLOYEE.copy()

        response = self.client.get("/audit")

        self.assertEqual(response.status_code, 403)

        self.mock_report.assert_not_called()

        self.mock_audit.assert_called_once_with(
            user=self.user,
            outcome="denied",
            reason="access_denied"
        )


    # 3. Manager cannot access Security Centre
    def test_03_manager_denied(self):

        self.user = MANAGER.copy()

        response = self.client.get("/audit")

        self.assertEqual(response.status_code, 403)

        self.mock_report.assert_not_called()


    # 4. HR role alone is insufficient
    def test_04_unlisted_hr_denied(self):

        self.user = UNLISTED_HR.copy()

        response = self.client.get("/audit")

        self.assertEqual(response.status_code, 403)

        self.mock_report.assert_not_called()


    # 5. Unauthorized POST request
    def test_05_unauthorized_post(self):

        self.user = EMPLOYEE.copy()

        response = self.post_audit(
            "trace",
            TRACE_ID
        )

        self.assertEqual(response.status_code, 403)

        self.mock_report.assert_not_called()


    # 6. Authorized HR dashboard
    def test_06_authorized_summary(self):

        response = self.client.get("/audit")

        self.assertEqual(response.status_code, 200)

        self.assertIn(
            b"Security Centre",
            response.data
        )

        self.mock_report.assert_called_once_with(
            "summary",
            ""
        )


    # 7. Role-based sidebar visibility
    def test_07_sidebar_permissions(self):

        for user, allowed in [
            (EMPLOYEE, False),
            (MANAGER, False),
            (UNLISTED_HR, False),
            (HR, True)
        ]:

            with self.subTest(
                employee_id=user["employee_id"]
            ):

                self.user = user.copy()

                response = self.client.get(
                    "/dashboard"
                )

                self.assertEqual(
                    response.status_code,
                    200
                )

                visible = (
                    b"Security Centre" in response.data
                )

                self.assertEqual(visible, allowed)


    # 8. Missing CSRF token
    def test_08_missing_csrf(self):

        response = self.client.post(
            "/audit",
            data={
                "mode": "summary"
            }
        )

        self.assertEqual(response.status_code, 400)

        self.mock_report.assert_not_called()


    # 9. Invalid CSRF token
    def test_09_invalid_csrf(self):

        response = self.client.post(
            "/audit",
            data={
                "mode": "summary",
                "csrf_token": "invalid-token"
            }
        )

        self.assertEqual(response.status_code, 400)

        self.mock_report.assert_not_called()


    # 10. Trace investigation
    def test_10_trace_investigation(self):

        self.mock_report.return_value = make_report(
            mode="trace",
            value=TRACE_ID
        )

        response = self.post_audit(
            "trace",
            TRACE_ID
        )

        self.assertEqual(response.status_code, 200)

        self.assertIn(
            b"Trace investigation",
            response.data
        )

        self.assertIn(
            TRACE_ID.encode(),
            response.data
        )

        self.mock_report.assert_called_once_with(
            "trace",
            TRACE_ID
        )


    # 11. Filter by event category
    def test_11_event_filter(self):

        self.mock_report.return_value = make_report(
            mode="event",
            value="LEAVE_REVIEW"
        )

        response = self.post_audit(
            "event",
            "LEAVE_REVIEW"
        )

        self.assertEqual(response.status_code, 200)

        self.assertIn(
            b"LEAVE_REVIEW",
            response.data
        )

        self.mock_report.assert_called_once_with(
            "event",
            "LEAVE_REVIEW"
        )


    # 12. Quick report selections
    def test_12_quick_report_modes(self):

        for mode in (
            "summary",
            "recent",
            "incidents"
        ):

            with self.subTest(mode=mode):

                self.mock_report.reset_mock()

                self.mock_report.return_value = make_report(
                    mode=mode,
                    empty=(mode == "incidents")
                )

                response = self.post_audit(mode)

                self.assertEqual(
                    response.status_code,
                    200
                )

                self.mock_report.assert_called_once_with(
                    mode,
                    ""
                )


    # 13. GET query parameters cannot change report mode
    def test_13_get_filter_ignored(self):

        response = self.client.get(
            "/audit",
            query_string={
                "mode": "trace",
                "value": TRACE_ID
            }
        )

        self.assertEqual(response.status_code, 200)

        self.mock_report.assert_called_once_with(
            "summary",
            ""
        )


    # 14. Session expires during report retrieval
    def test_14_session_expiration(self):

        def expire_session(*args, **kwargs):

            self.authenticated = False

            return make_report(
                mode="trace",
                value=TRACE_ID
            )

        self.mock_report.side_effect = expire_session

        response = self.post_audit(
            "trace",
            TRACE_ID
        )

        self.assertEqual(response.status_code, 302)

        self.assertTrue(
            response.headers["Location"].endswith("/login")
        )

        self.assertNotIn(
            TRACE_ID.encode(),
            response.data
        )


    # 15. Empty audit result
    def test_15_empty_report(self):

        self.mock_report.return_value = make_report(
            mode="incidents",
            empty=True
        )

        response = self.post_audit("incidents")

        self.assertEqual(response.status_code, 200)

        self.assertIn(
            b"No matching audit records found.",
            response.data
        )


    # 16. Backend service failure
    def test_16_backend_failure(self):

        self.mock_report.return_value = {
            "ok": False,
            "message": "Security audit unavailable."
        }

        response = self.post_audit("summary")

        self.assertEqual(response.status_code, 200)

        self.assertIn(
            b"Security audit unavailable.",
            response.data
        )

        self.assertNotIn(
            REQUEST_ID.encode(),
            response.data
        )


if __name__ == "__main__":

    unittest.main(verbosity=2)
