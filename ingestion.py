from pathlib import Path
from uuid import uuid5, NAMESPACE_URL

import ollama

from qdrant_client import QdrantClient, models

from document_guardrails import scan_document
from document_access import get_document_metadata


BASE_DIR = Path(__file__).resolve().parent

KNOWLEDGE_DIR = BASE_DIR / "knowledge"
VECTOR_DB = BASE_DIR / "vector_db"

COLLECTION = "company_policies"

EMBEDDING_MODEL = "nomic-embed-text"
EMBEDDING_DIMENSION = 768

ollama_client = ollama.Client(
    host="http://127.0.0.1:11434"
)


def ingest_documents():

    if not KNOWLEDGE_DIR.is_dir():
        raise FileNotFoundError("Knowledge directory not found.")

    points = []
    blocked = 0

    print("Starting ACL-aware document ingestion...\n")

    for file in sorted(KNOWLEDGE_DIR.glob("*.txt")):

        try:

            text = file.read_text(
                encoding="utf-8"
            ).strip()

        except (OSError, UnicodeError):

            blocked += 1

            print(f"Blocked: {file.name!r}")
            print("Reason: document_read_error\n")

            continue

        # Checkpoint 1: Document guardrails
        security_result = scan_document(file.name, text)

        if not security_result["ok"]:

            blocked += 1

            print(f"Blocked: {file.name!r}")
            print(f"Reason: {security_result['reason']}\n")

            continue

        # Checkpoint 2: Document access policy
        metadata = get_document_metadata(file.name)

        if metadata is None:

            blocked += 1

            print(f"Blocked: {file.name!r}")
            print("Reason: unregistered_document\n")

            continue

        # Generate document embedding
        response = ollama_client.embed(
            model=EMBEDDING_MODEL,
            input="search_document: " + text
        )

        embedding = response.embeddings[0]

        if len(embedding) != EMBEDDING_DIMENSION:
            raise ValueError("Unexpected embedding dimensions.")

        point_id = str(
            uuid5(NAMESPACE_URL, file.name)
        )

        # Store document with access permissions
        points.append(
            models.PointStruct(
                id=point_id,
                vector=embedding,
                payload={
                    **metadata,
                    "text": text
                }
            )
        )

        print(f"Processed: {file.name}")

        print(
            f"Embedding dimensions: {len(embedding)}"
        )

        print(
            f"Classification: {metadata['classification']}"
        )

        print(
            f"Allowed roles: {', '.join(metadata['allowed_roles'])}\n"
        )

    client = QdrantClient(path=str(VECTOR_DB))

    try:

        # Rebuild collection with updated metadata
        if client.collection_exists(COLLECTION):

            client.delete_collection(
                collection_name=COLLECTION
            )

        client.create_collection(
            collection_name=COLLECTION,
            vectors_config=models.VectorParams(
                size=EMBEDDING_DIMENSION,
                distance=models.Distance.COSINE
            )
        )

        if points:

            client.upsert(
                collection_name=COLLECTION,
                points=points,
                wait=True
            )

        print("ACL-aware document ingestion completed!")
        print(f"Documents processed: {len(points)}")
        print(f"Documents blocked: {blocked}")

    finally:

        client.close()


if __name__ == "__main__":

    ingest_documents()