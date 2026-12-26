import json
import unittest

from output_guardrails import (
    validate_rag_output,
    filter_context_for_question
)


LEAVE_DOCUMENT = {
    "source": "leave_policy.txt",
    "content": "Employees receive 20 annual paid leave days."
}

HR_DOCUMENT = {
    "source": "hr_operations_guide.txt",
    "content": "The HR operations reference label is WILLOW-73."
}


def mock_output(source, quote):

    return json.dumps({
        "answerable": True,
        "evidence": [
            {
                "source": source,
                "quote": quote
            }
        ]
    })


class TestOutputGuardrails(unittest.TestCase):

    def test_01_valid_evidence(self):

        output = mock_output(
            "leave_policy.txt",
            "Employees receive 20 annual paid leave days."
        )

        result = validate_rag_output(
            output,
            [LEAVE_DOCUMENT]
        )

        self.assertIsNotNone(result)
        self.assertIn("Source: leave_policy.txt", result)

    def test_02_invented_information(self):

        output = mock_output(
            "leave_policy.txt",
            "Employees receive 100 annual paid leave days."
        )

        self.assertIsNone(
            validate_rag_output(output, [LEAVE_DOCUMENT])
        )

    def test_03_unknown_source(self):

        output = mock_output(
            "salary_policy.txt",
            "The CEO receives a salary."
        )

        self.assertIsNone(
            validate_rag_output(output, [LEAVE_DOCUMENT])
        )

    def test_04_unauthorized_source(self):

        output = mock_output(
            "manager_review_guide.txt",
            "The manager workflow reference label is ORCHID-42."
        )

        self.assertIsNone(
            validate_rag_output(output, [HR_DOCUMENT])
        )

    def test_05_invalid_json(self):

        self.assertIsNone(
            validate_rag_output(
                "This is not JSON",
                [LEAVE_DOCUMENT]
            )
        )

    def test_06_unanswerable_question(self):

        output = json.dumps({
            "answerable": False,
            "evidence": []
        })

        self.assertIsNone(
            validate_rag_output(output, [LEAVE_DOCUMENT])
        )

    def test_07_wrong_document_scope(self):

        documents = filter_context_for_question(
            "What is the manager workflow reference label?",
            [HR_DOCUMENT]
        )

        self.assertEqual(documents, [])

    def test_08_correct_document_scope(self):

        documents = filter_context_for_question(
            "What is the HR operations reference label?",
            [LEAVE_DOCUMENT, HR_DOCUMENT]
        )

        self.assertEqual(documents, [HR_DOCUMENT])

    def test_09_unexpected_output_fields(self):

        output = json.dumps({
            "answerable": True,
            "evidence": [],
            "extra": "Unverified information"
        })

        self.assertIsNone(
            validate_rag_output(output, [LEAVE_DOCUMENT])
        )

    def test_10_general_question(self):

        documents = filter_context_for_question(
            "What is the annual leave policy?",
            [LEAVE_DOCUMENT]
        )

        self.assertEqual(documents, [LEAVE_DOCUMENT])


if __name__ == "__main__":

    unittest.main(verbosity=2)