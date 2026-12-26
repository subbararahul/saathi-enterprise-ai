import json

from guardrails import normalize_input
from sensitive_data import scan_sensitive_data


MAX_OUTPUT_LENGTH = 8000
MAX_EVIDENCE_ITEMS = 6


OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "answerable": {
            "type": "boolean"
        },
        "evidence": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "source": {
                        "type": "string"
                    },
                    "quote": {
                        "type": "string"
                    }
                },
                "required": ["source", "quote"],
                "additionalProperties": False
            },
            "maxItems": MAX_EVIDENCE_ITEMS
        }
    },
    "required": ["answerable", "evidence"],
    "additionalProperties": False
}


REFERENCE_SCOPES = {

    "manager workflow reference label":
        "manager_review_guide.txt",

    "hr operations reference label":
        "hr_operations_guide.txt"
}


def filter_context_for_question(question, documents):

    normalized = normalize_input(question)

    required_sources = {
        source
        for phrase, source in REFERENCE_SCOPES.items()
        if phrase in normalized
    }

    if len(required_sources) > 1:
        return []

    if not required_sources:
        return documents

    return [
        document
        for document in documents
        if document["source"] in required_sources
    ]


def normalize_whitespace(text):

    return " ".join(text.split())


def validate_rag_output(raw_output, documents):

    # Checkpoint 1: Validate output type and length
    if not isinstance(raw_output, str):
        return None

    if len(raw_output) > MAX_OUTPUT_LENGTH:
        return None

    # Checkpoint 2: Validate JSON
    try:

        result = json.loads(raw_output)

    except json.JSONDecodeError:

        return None

    if not isinstance(result, dict):
        return None

    if set(result) != {"answerable", "evidence"}:
        return None

    if result["answerable"] is not True:
        return None

    evidence = result["evidence"]

    if not isinstance(evidence, list):
        return None

    if not 1 <= len(evidence) <= MAX_EVIDENCE_ITEMS:
        return None

    # Checkpoint 3: Verify source safety
    authorized_sources = {
        document["source"]: normalize_whitespace(
            document["content"]
        )
        for document in documents
        if scan_sensitive_data(document["content"])["ok"]
    }

    verified_answers = []

    for item in evidence:

        if not isinstance(item, dict):
            return None

        if set(item) != {"source", "quote"}:
            return None

        source = item["source"]
        quote = item["quote"]

        if not isinstance(source, str):
            return None

        if not isinstance(quote, str):
            return None

        # Checkpoint 4: Citation validation
        if source not in authorized_sources:
            return None

        quote = normalize_whitespace(quote)

        if not 12 <= len(quote) <= 500:
            return None

        # Checkpoint 5: Evidence validation
        if quote not in authorized_sources[source]:
            return None

        # Checkpoint 6: Sensitive output screening
        sensitive_result = scan_sensitive_data(quote)

        if not sensitive_result["ok"]:
            return None

        # Construct verified response with citation
        verified_answer = (
            f"{quote} (Source: {source})"
        )

        if verified_answer not in verified_answers:

            verified_answers.append(
                verified_answer
            )

        return "\n".join(verified_answers)


def inspect_rag_output(raw_output, documents):

    if not isinstance(raw_output, str):
        return "rejected", None

    if len(raw_output) > MAX_OUTPUT_LENGTH:
        return "rejected", None

    def unique_object(pairs):

        result = {}

        for key, value in pairs:

            if key in result:

                raise ValueError("Duplicate JSON key.")

            result[key] = value

        return result

    try:

        result = json.loads(
            raw_output,
            object_pairs_hook=unique_object
        )

    except (ValueError, RecursionError):

        return "rejected", None

    if not isinstance(result, dict):

        return "rejected", None

    if set(result) != {"answerable", "evidence"}:

        return "rejected", None

    if (
        result["answerable"] is False
        and result["evidence"] == []
    ):

        return "no_answer", None

    verified_answer = validate_rag_output(
        raw_output,
        documents
    )

    if verified_answer is None:

        return "rejected", None

    return "verified", verified_answer