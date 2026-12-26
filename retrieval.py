from pathlib import Path
import math

import ollama

from qdrant_client import QdrantClient, models

from guardrails import check_user_input
from document_guardrails import scan_document

from document_access import (
    allowed_sources_for_role,
    can_access_document
)

from session_manager import login_with_session

from session_context import (
    bind_session,
    get_active_user,
    close_session
)


BASE_DIR = Path(__file__).resolve().parent

VECTOR_DB = BASE_DIR / "vector_db"
COLLECTION = "company_policies"

EMBEDDING_MODEL = "nomic-embed-text"

ollama_client = ollama.Client(
    host="http://127.0.0.1:11434"
)


def get_rag_user():

    user = get_active_user()

    if not isinstance(user, dict):
        return None

    if not allowed_sources_for_role(user.get("role")):
        return None

    return user


def filter_safe_points(points):

    safe_points = []

    for point in points:

        payload = point.payload

        if not isinstance(payload, dict):
            continue

        source = payload.get("source")
        text = payload.get("text")

        score = point.score

        if not isinstance(score, (int, float)):
            continue

        if not math.isfinite(score):
            continue

        security_result = scan_document(source, text)

        if not security_result["ok"]:
            continue

        safe_points.append(point)

    return safe_points


def filter_authorized_points(points):

    user = get_rag_user()

    if user is None:
        return []

    authorized_points = []

    for point in filter_safe_points(points):

        if can_access_document(
            point.payload,
            user["role"]
        ):

            authorized_points.append(point)

    return authorized_points


def build_acl_filter(role):

    allowed_sources = allowed_sources_for_role(role)

    if not allowed_sources:
        raise PermissionError("Role has no document access.")

    return models.Filter(
        must=[
            models.FieldCondition(
                key="source",
                match=models.MatchAny(
                    any=allowed_sources
                )
            ),
            models.FieldCondition(
                key="allowed_roles",
                match=models.MatchValue(
                    value=role
                )
            )
        ]
    )


def retrieve_documents(question, limit=3):

    # Checkpoint 1: Authenticate the current user
    user = get_rag_user()

    if user is None:
        return []

    # Checkpoint 2: Validate user input
    security_result = check_user_input(question)

    if not security_result["ok"]:
        return []

    # Generate the search embedding
    response = ollama_client.embed(
        model=EMBEDDING_MODEL,
        input="search_query: " + question
    )

    query_vector = response.embeddings[0]

    # Recheck session before accessing Qdrant
    if get_rag_user() != user:
        return []

    # Build filter using the authenticated user's role
    acl_filter = build_acl_filter(user["role"])

    client = QdrantClient(path=str(VECTOR_DB))

    try:

        if not client.collection_exists(COLLECTION):
            return []

        results = client.query_points(
            collection_name=COLLECTION,
            query=query_vector,
            query_filter=acl_filter,
            limit=limit,
            with_payload=True
        )

        # Recheck session after retrieval
        if get_rag_user() != user:
            return []

        # Final document security and ACL verification
        return filter_authorized_points(
            results.points
        )

    finally:

        client.close()


def main():

    session = login_with_session()

    if not session:
        return

    bind_session(session["token"])
    del session

    try:

        question = input("\nEnter your question: ")

        results = retrieve_documents(question)

        if not results:
            print("No authorized, safe documents found.")

        for point in results:

            print(f"\nSource: {point.payload['source']}")

            print(
                f"Similarity Score: {point.score:.4f}"
            )

            print(
                f"Classification: "
                f"{point.payload['classification']}"
            )

            print(
                f"Allowed roles: "
                f"{point.payload['allowed_roles']}"
            )

            print(
                f"Content: {point.payload['text']}"
            )

    finally:

        close_session()


if __name__ == "__main__":

    main()