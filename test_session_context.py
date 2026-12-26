import unittest

from unittest.mock import patch

from concurrent.futures import ThreadPoolExecutor

from threading import Barrier

import session_context as context


# Synthetic test tokens
EMPLOYEE_TOKEN = "demo-employee-token"
MANAGER_TOKEN = "demo-manager-token"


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


class TestSessionContext(unittest.TestCase):

    def setUp(self):

        self.sessions = {
            EMPLOYEE_TOKEN: EMPLOYEE,
            MANAGER_TOKEN: MANAGER
        }

        self.revoked_tokens = set()

        # Mock database session validation
        def fake_validate(token):

            if token in self.revoked_tokens:

                return None

            user = self.sessions.get(token)

            if user is None:

                return None

            return dict(user)

        # Mock database session revocation
        def fake_revoke(token):

            if (
                token not in self.sessions
                or token in self.revoked_tokens
            ):

                return False

            self.revoked_tokens.add(token)

            return True

        validate_patch = patch.object(
            context,
            "validate_session",
            side_effect=fake_validate
        )

        self.validate = validate_patch.start()

        self.addCleanup(validate_patch.stop)

        revoke_patch = patch.object(
            context,
            "revoke_session",
            side_effect=fake_revoke
        )

        self.revoke = revoke_patch.start()

        self.addCleanup(revoke_patch.stop)

        context.clear_session_context()

        self.addCleanup(
            context.clear_session_context
        )


    def test_01_no_active_session(self):

        self.assertIsNone(
            context.get_active_user()
        )


    def test_02_valid_session_binding(self):

        user = context.bind_session(
            EMPLOYEE_TOKEN
        )

        self.assertEqual(
            user["employee_id"],
            "EMP001"
        )

        self.assertEqual(
            context.get_active_user(),
            EMPLOYEE
        )


    def test_03_invalid_token_clears_old_identity(self):

        context.bind_session(
            EMPLOYEE_TOKEN
        )

        result = context.bind_session(
            "invalid-token"
        )

        self.assertIsNone(result)

        self.assertIsNone(
            context.get_active_user()
        )


    def test_04_authorized_token_retrieval(self):

        context.bind_session(
            EMPLOYEE_TOKEN
        )

        token = context.get_active_session_token(
            "EMP001"
        )

        self.assertEqual(
            token,
            EMPLOYEE_TOKEN
        )


    def test_05_identity_mismatch_rejected(self):

        context.bind_session(
            EMPLOYEE_TOKEN
        )

        with self.assertRaises(PermissionError):

            context.get_active_session_token(
                "EMP003"
            )


    def test_06_clear_does_not_revoke(self):

        context.bind_session(
            EMPLOYEE_TOKEN
        )

        context.clear_session_context()

        self.assertIsNone(
            context.get_active_user()
        )

        self.revoke.assert_not_called()

        # Existing database session remains valid
        user = context.bind_session(
            EMPLOYEE_TOKEN
        )

        self.assertEqual(user, EMPLOYEE)


    def test_07_logout_revokes(self):

        context.bind_session(
            EMPLOYEE_TOKEN
        )

        result = context.close_session()

        self.assertTrue(result)

        self.assertIsNone(
            context.get_active_user()
        )

        self.revoke.assert_called_once_with(
            EMPLOYEE_TOKEN
        )

        self.assertIsNone(
            context.bind_session(
                EMPLOYEE_TOKEN
            )
        )


    def test_08_scope_restores_previous_identity(self):

        context.bind_session(
            EMPLOYEE_TOKEN
        )

        with context.session_scope(
            MANAGER_TOKEN
        ) as user:

            self.assertEqual(
                user,
                MANAGER
            )

            self.assertEqual(
                context.get_active_user(),
                MANAGER
            )

        self.assertEqual(
            context.get_active_user(),
            EMPLOYEE
        )


    def test_09_invalid_scope_masks_previous_identity(self):

        context.bind_session(
            EMPLOYEE_TOKEN
        )

        with context.session_scope(
            "invalid-token"
        ) as user:

            self.assertIsNone(user)

            self.assertIsNone(
                context.get_active_user()
            )

        self.assertEqual(
            context.get_active_user(),
            EMPLOYEE
        )


    def test_10_scope_cleanup_after_exception(self):

        with self.assertRaises(RuntimeError):

            with context.session_scope(
                EMPLOYEE_TOKEN
            ):

                raise RuntimeError(
                    "Simulated request failure."
                )

        self.assertIsNone(
            context.get_active_user()
        )


    def test_11_concurrent_session_isolation(self):

        barrier = Barrier(2)

        def process_request(
            token,
            expected_id
        ):

            with context.session_scope(
                token
            ):

                barrier.wait(timeout=5)

                user = context.get_active_user()

                self.assertEqual(
                    user["employee_id"],
                    expected_id
                )

                self.assertEqual(
                    context.get_active_session_token(
                        expected_id
                    ),
                    token
                )

                result = user["employee_id"]

            self.assertIsNone(
                context.get_active_user()
            )

            return result

        with ThreadPoolExecutor(
            max_workers=2
        ) as executor:

            employee_future = executor.submit(
                process_request,
                EMPLOYEE_TOKEN,
                "EMP001"
            )

            manager_future = executor.submit(
                process_request,
                MANAGER_TOKEN,
                "EMP003"
            )

            self.assertEqual(
                employee_future.result(timeout=10),
                "EMP001"
            )

            self.assertEqual(
                manager_future.result(timeout=10),
                "EMP003"
            )


    def test_12_expired_session_not_cached(self):

        context.bind_session(
            EMPLOYEE_TOKEN
        )

        # Simulate session expiry or invalidation
        del self.sessions[EMPLOYEE_TOKEN]

        self.assertIsNone(
            context.get_active_user()
        )

        with self.assertRaises(PermissionError):

            context.get_active_session_token(
                "EMP001"
            )


    def test_13_logout_does_not_revoke_other_session(self):

        context.bind_session(
            EMPLOYEE_TOKEN
        )

        with context.session_scope(
            MANAGER_TOKEN
        ):

            self.assertTrue(
                context.close_session()
            )

        self.assertEqual(
            context.get_active_user(),
            EMPLOYEE
        )

        self.assertIn(
            MANAGER_TOKEN,
            self.revoked_tokens
        )

        self.assertNotIn(
            EMPLOYEE_TOKEN,
            self.revoked_tokens
        )


    def test_14_scope_leaves_no_identity(self):

        with context.session_scope(
            EMPLOYEE_TOKEN
        ):

            self.assertEqual(
                context.get_active_user(),
                EMPLOYEE
            )

        self.assertIsNone(
            context.get_active_user()
        )

        self.revoke.assert_not_called()


if __name__ == "__main__":

    unittest.main(verbosity=2)