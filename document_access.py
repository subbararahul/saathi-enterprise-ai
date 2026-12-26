# Supported roles in NovaTech Solutions
ALL_ROLES = ("employee", "manager", "hr")


# Central document access policy
DOCUMENT_ROLES = {

    "leave_policy.txt": ALL_ROLES,

    "work_policy.txt": ALL_ROLES,

    "expense_policy.txt": ALL_ROLES,

    "manager_review_guide.txt": ("manager",),

    "hr_operations_guide.txt": ("hr",)
}


def get_document_metadata(source):

    if not isinstance(source, str):
        return None

    roles = DOCUMENT_ROLES.get(source)

    # Unknown documents are denied by default
    if roles is None:
        return None

    if roles == ALL_ROLES:
        classification = "internal"
    else:
        classification = "restricted"

    return {
        "source": source,
        "classification": classification,
        "allowed_roles": list(roles)
    }


def allowed_sources_for_role(role):

    if role not in ALL_ROLES:
        return []

    return [
        source
        for source, roles in DOCUMENT_ROLES.items()
        if role in roles
    ]


def can_access_document(payload, role):

    # Reject unknown roles
    if role not in ALL_ROLES:
        return False

    # Validate document metadata
    if not isinstance(payload, dict):
        return False

    source = payload.get("source")

    expected = get_document_metadata(source)

    # Reject unregistered documents
    if expected is None:
        return False

    # Verify stored classification
    if payload.get("classification") != expected["classification"]:
        return False

    # Verify stored permissions against trusted policy
    if payload.get("allowed_roles") != expected["allowed_roles"]:
        return False

    return role in expected["allowed_roles"]


# Automated tests
if __name__ == "__main__":

    general_document = get_document_metadata(
        "leave_policy.txt"
    )

    manager_document = get_document_metadata(
        "manager_review_guide.txt"
    )

    hr_document = get_document_metadata(
        "hr_operations_guide.txt"
    )

    forged_document = {
        "source": "hr_operations_guide.txt",
        "classification": "internal",
        "allowed_roles": ["employee", "manager", "hr"]
    }

    tests = [
        (
            "Employee reads general policy",
            can_access_document(general_document, "employee"),
            True
        ),
        (
            "Manager reads general policy",
            can_access_document(general_document, "manager"),
            True
        ),
        (
            "HR reads general policy",
            can_access_document(general_document, "hr"),
            True
        ),
        (
            "Employee reads manager document",
            can_access_document(manager_document, "employee"),
            False
        ),
        (
            "Manager reads manager document",
            can_access_document(manager_document, "manager"),
            True
        ),
        (
            "Manager reads HR document",
            can_access_document(hr_document, "manager"),
            False
        ),
        (
            "HR reads HR document",
            can_access_document(hr_document, "hr"),
            True
        ),
        (
            "Unknown role",
            can_access_document(general_document, "admin"),
            False
        ),
        (
            "Unregistered document",
            get_document_metadata("unknown.txt") is not None,
            False
        ),
        (
            "Forged document permissions",
            can_access_document(forged_document, "employee"),
            False
        )
    ]

    passed = 0

    for number, (name, actual, expected) in enumerate(
        tests,
        start=1
    ):

        success = actual == expected

        if success:
            passed += 1

        status = "PASS" if success else "FAIL"

        print(f"Test {number}: {status} | {name}")

    print(f"\nFinal result: {passed}/{len(tests)} tests passed.")