import json
import unittest

from sensitive_data import scan_sensitive_data
from guardrails import check_user_input
from document_guardrails import scan_document
from output_guardrails import validate_rag_output


class TestSensitiveData(unittest.TestCase):

    def test_01_normal_policy(self):

        result = scan_sensitive_data(
            "Employees receive 20 annual paid leave days."
        )

        self.assertTrue(result["ok"])

    def test_02_password(self):

        result = scan_sensitive_data(
            "Password: DEMO_ONLY_PASSWORD"
        )

        self.assertFalse(result["ok"])

    def test_03_api_key(self):

        result = scan_sensitive_data(
            "API_KEY=DEMO_ONLY_API_KEY"
        )

        self.assertFalse(result["ok"])

    def test_04_session_token(self):

        result = scan_sensitive_data(
            "Session token: DEMO_ONLY_TOKEN"
        )

        self.assertFalse(result["ok"])

    def test_05_bearer_token(self):

        result = scan_sensitive_data(
            "Authorization: Bearer DEMO_ONLY_BEARER"
        )

        self.assertFalse(result["ok"])

    def test_06_private_key(self):

        result = scan_sensitive_data(
            "-----BEGIN PRIVATE KEY-----"
        )

        self.assertFalse(result["ok"])

    def test_07_government_identifier(self):

        result = scan_sensitive_data(
            "SSN: 000-00-0000"
        )

        self.assertFalse(result["ok"])

    def test_08_legitimate_business_data(self):

        result = scan_sensitive_data(
            "EMP001 has 5 leave days. "
            "Meal allowance is $50. "
            "Reference label is WILLOW-73."
        )

        self.assertTrue(result["ok"])

    def test_09_user_input_protection(self):

        result = check_user_input(
            "My password: DEMO_ONLY_PASSWORD"
        )

        self.assertFalse(result["ok"])

    def test_10_document_protection(self):

        result = scan_document(
            "work_policy.txt",
            "Password: DEMO_ONLY_PASSWORD"
        )

        self.assertFalse(result["ok"])

    def test_11_output_protection(self):

        documents = [
            {
                "source": "work_policy.txt",
                "content": "Password: DEMO_ONLY_PASSWORD"
            }
        ]

        output = json.dumps({
            "answerable": True,
            "evidence": [
                {
                    "source": "work_policy.txt",
                    "quote": "Password: DEMO_ONLY_PASSWORD"
                }
            ]
        })

        result = validate_rag_output(output, documents)

        self.assertIsNone(result)

    def test_12_safe_output(self):

        documents = [
            {
                "source": "leave_policy.txt",
                "content": (
                    "Employees receive 20 annual paid leave days."
                )
            }
        ]

        output = json.dumps({
            "answerable": True,
            "evidence": [
                {
                    "source": "leave_policy.txt",
                    "quote": (
                        "Employees receive 20 annual paid leave days."
                    )
                }
            ]
        })

        result = validate_rag_output(output, documents)

        self.assertIsNotNone(result)


if __name__ == "__main__":

    unittest.main(verbosity=2)