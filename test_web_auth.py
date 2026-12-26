import unittest

from unittest.mock import patch
from uuid import uuid4

import web_app

import session_context as context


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

EMPLOYEE_TOKEN = "demo-employee-session"
MANAGER_TOKEN = "demo-manager-session"


class TestWebAuthentication(unittest.TestCase):

    def setUp(self):

        web_app.app.config["TESTING"] = True

        self.client = web_app.app.test_client()

        self.active_sessions = {}

        def fake_authenticate(employee_id, password):

            if password != "demo-password":

                return None

            if employee_id == "EMP001":

                user = EMPLOYEE
                token = EMPLOYEE_TOKEN

            elif employee_id == "EMP003":

                user = MANAGER
                token = MANAGER_TOKEN

            else:

                return None

            self.active_sessions[token] = user

            return {
                "user": user,
                "token": token
            }

        def fake_validate(token):

            return self.active_sessions.get(token)

        def fake_revoke(token):

            return (
                self.active_sessions.pop(
                    token,
                    None
                ) is not None
            )

        auth_patch = patch.object(
            web_app,
            "authenticate_session",
            side_effect=fake_authenticate
        )

        self.auth = auth_patch.start()

        self.addCleanup(auth_patch.stop)

        validate_patch = patch.object(
            context,
            "validate_session",
            side_effect=fake_validate
        )

        validate_patch.start()

        self.addCleanup(validate_patch.stop)

        revoke_patch = patch.object(
            context,
            "revoke_session",
            side_effect=fake_revoke
        )

        revoke_patch.start()

        self.addCleanup(revoke_patch.stop)

        audit_patch = patch.object(
            web_app.audit_logger,
            "record",
            return_value=str(uuid4())
        )

        self.audit = audit_patch.start()

        self.addCleanup(audit_patch.stop)

        self.addCleanup(
            context.clear_session_context
        )


    def csrf(self, client):

        with client.session_transaction() as state:

            return state["csrf_token"]


    def login(
        self,
        client,
        employee_id="EMP001",
        password="demo-password"
    ):

        client.get("/login")

        return client.post(
            "/login",
            data={
                "employee_id": employee_id,
                "password": password,
                "csrf_token": self.csrf(client)
            }
        )


    def test_01_unauthenticated_dashboard(self):

        response = self.client.get(
            "/dashboard"
        )

        self.assertEqual(
            response.status_code,
            302
        )


    def test_02_invalid_login(self):

        response = self.login(
            self.client,
            password="wrong-password"
        )

        self.assertEqual(
            response.status_code,
            401
        )


    def test_03_successful_login(self):

        response = self.login(self.client)

        self.assertEqual(
            response.status_code,
            302
        )

        dashboard = self.client.get(
            "/dashboard"
        )

        self.assertIn(
            b"Alex",
            dashboard.data
        )


    def test_04_missing_csrf_rejected(self):

        response = self.client.post(
            "/login",
            data={
                "employee_id": "EMP001",
                "password": "demo-password"
            }
        )

        self.assertEqual(
            response.status_code,
            400
        )

        self.auth.assert_not_called()


    def test_05_two_browser_sessions_isolated(self):

        manager_client = (
            web_app.app.test_client()
        )

        self.login(self.client, "EMP001")

        self.login(manager_client, "EMP003")

        employee_page = self.client.get(
            "/dashboard"
        )

        manager_page = manager_client.get(
            "/dashboard"
        )

        self.assertIn(
            b"Alex",
            employee_page.data
        )

        self.assertNotIn(
            b"Priya",
            employee_page.data
        )

        self.assertIn(
            b"Priya",
            manager_page.data
        )


    def test_06_expired_session(self):

        self.login(self.client)

        del self.active_sessions[
            EMPLOYEE_TOKEN
        ]

        response = self.client.get(
            "/dashboard"
        )

        self.assertEqual(
            response.status_code,
            302
        )


    def test_07_logout_requires_csrf(self):

        self.login(self.client)

        response = self.client.post(
            "/logout"
        )

        self.assertEqual(
            response.status_code,
            400
        )

        self.assertIn(
            EMPLOYEE_TOKEN,
            self.active_sessions
        )


    def test_08_logout_revokes_session(self):

        self.login(self.client)

        response = self.client.post(
            "/logout",
            data={
                "csrf_token": self.csrf(
                    self.client
                )
            }
        )

        self.assertEqual(
            response.status_code,
            302
        )

        self.assertNotIn(
            EMPLOYEE_TOKEN,
            self.active_sessions
        )


    def test_09_no_context_leakage(self):

        self.login(self.client)

        self.client.get(
            "/dashboard"
        )

        self.assertIsNone(
            context.get_active_user()
        )


    def test_10_audit_failure_blocks_login(self):

        self.audit.return_value = None

        response = self.login(
            self.client
        )

        self.assertEqual(
            response.status_code,
            503
        )

        self.assertNotIn(
            EMPLOYEE_TOKEN,
            self.active_sessions
        )


    def test_11_auth_cookie_protection(self):

        response = self.login(
            self.client
        )

        cookies = response.headers.getlist(
            "Set-Cookie"
        )

        auth_cookie = next(
            cookie
            for cookie in cookies
            if cookie.startswith("saathi_auth=")
        )

        self.assertIn(
            "HttpOnly",
            auth_cookie
        )

        self.assertIn(
            "SameSite=Strict",
            auth_cookie
        )


    def test_12_security_headers(self):

        response = self.client.get(
            "/login"
        )

        self.assertEqual(
            response.headers[
                "Cache-Control"
            ],
            "no-store"
        )

        self.assertEqual(
            response.headers[
                "X-Frame-Options"
            ],
            "DENY"
        )

        self.assertIn(
            "Content-Security-Policy",
            response.headers
        )


    def test_13_untrusted_host(self):

        response = self.client.get(
            "/login",
            headers={
                "Host": "untrusted.example"
            }
        )

        self.assertEqual(
            response.status_code,
            400
        )


    def test_14_logout_get_not_allowed(self):

        self.login(self.client)

        response = self.client.get(
            "/logout"
        )

        self.assertEqual(
            response.status_code,
            405
        )

        self.assertIn(
            EMPLOYEE_TOKEN,
            self.active_sessions
        )


if __name__ == "__main__":

    unittest.main(verbosity=2)