
import asyncio
import json
import secrets
import sys

from pathlib import Path

from mcp import Client, StdioServerParameters

from mcp_security import (
    SESSION_ENV,
    get_mcp_environment
)

from session_manager import login_with_session

from session_context import (
    bind_session,
    close_session
)


BASE_DIR = Path(__file__).resolve().parent


# Internal MCP communication function
async def call_review_tool_raw(
    tool_name,
    arguments,
    environment,
    mode="read",
    preview=None
):

    server_args = [
        str(BASE_DIR / "review_mcp_server.py"),
        "--mode",
        mode
    ]

    if mode == "write":

        server_args.extend([
            "--preview-json",
            json.dumps(preview)
        ])

    server = StdioServerParameters(

        command=sys.executable,

        args=server_args,

        env=environment
    )

    try:

        async with Client(
            server,
            cache=None
        ) as client:

            result = await client.call_tool(
                tool_name,
                arguments
            )

            if result.is_error:

                return {
                    "ok": False,
                    "message": "MCP tool execution failed."
                }

            data = result.structured_content

            if not isinstance(data, dict):

                return {
                    "ok": False,
                    "message": "Invalid MCP response."
                }

            return data

    except Exception:

        return {
            "ok": False,
            "message": (
                "MCP communication failed. "
                "Check request status before retrying a write."
            )
        }


# Authenticated MCP call
async def call_review_tool(
    user_id,
    tool_name,
    arguments,
    mode="read",
    preview=None
):

    try:

        environment = get_mcp_environment(
            user_id
        )

    except PermissionError:

        return {
            "ok": False,
            "message": "Invalid session or identity mismatch."
        }

    return await call_review_tool_raw(
        tool_name,
        arguments,
        environment,
        mode,
        preview
    )


# Synchronous wrapper
def run_tool(*args, **kwargs):

    return asyncio.run(
        call_review_tool(*args, **kwargs)
    )


# Tool 1: Leave request tracking
def get_leave_requests_via_mcp(
    user_id,
    target_id=None
):

    return run_tool(
        user_id=user_id,
        tool_name="list_requests",
        arguments={
            "target_id": target_id
        }
    )


# Tool 2: Review preview
def prepare_review_via_mcp(
    user_id,
    request_id,
    decision
):

    return run_tool(
        user_id=user_id,
        tool_name="prepare_review",
        arguments={
            "request_id": request_id,
            "decision": decision
        }
    )


# Tool 3: Confirmed manager decision
def submit_review_via_mcp(
    user_id,
    preview,
    confirmed=False
):

    if confirmed is not True:

        return {
            "ok": False,
            "message": "Review cancelled."
        }

    print("Calling authenticated review tool via MCP...")

    return run_tool(
        user_id=user_id,
        tool_name="submit_confirmed_review",
        arguments={},
        mode="write",
        preview=preview
    )


# Independent security tests
def test_secure_review():

    session = login_with_session()

    if session is None:
        return

    user = bind_session(session["token"])

    del session

    if user is None:
        return

    user_id = user["employee_id"]

    request_id = (
        "6429183b-10f0-4c51-a28f-530e6d8c7f74"
    )

    # Invalid preview for safe negative testing
    preview = {
        "ok": False,
        "reviewer_id": user_id
    }

    try:

        environment = get_mcp_environment(
            user_id
        )

        print("\nTest 1: View own requests")

        result = get_leave_requests_via_mcp(user_id)

        if result.get("ok"):

            print({
                "ok": True,
                "employee": result["employee_name"],
                "total_requests": result["total_requests"]
            })

        else:

            print(result)


        print("\nTest 2: Unauthorized employee access")

        print(
            get_leave_requests_via_mcp(
                user_id,
                "EMP002"
            )
        )


        print("\nTest 3: Employee attempts manager review")

        print(
            prepare_review_via_mcp(
                user_id,
                request_id,
                "approve"
            )
        )


        print("\nTest 4: Actor identity mismatch")

        print(
            prepare_review_via_mcp(
                "EMP003",
                request_id,
                "approve"
            )
        )


        print("\nTest 5: Missing session token")

        print(
            asyncio.run(
                call_review_tool_raw(
                    "list_requests",
                    {},
                    {SESSION_ENV: ""}
                )
            )
        )


        print("\nTest 6: Invalid token on write operation")

        print(
            asyncio.run(
                call_review_tool_raw(
                    "submit_confirmed_review",
                    {},
                    {
                        SESSION_ENV:
                        secrets.token_urlsafe(32)
                    },
                    mode="write",
                    preview=preview
                )
            )
        )


        print("\nTest 7: Employee attempts write operation")

        print(
            asyncio.run(
                call_review_tool_raw(
                    "submit_confirmed_review",
                    {},
                    environment,
                    mode="write",
                    preview=preview
                )
            )
        )

    finally:

        print(
            "\nSession revoked:",
            close_session()
        )


    print("\nTest 8: Write operation after logout")

    print(
        asyncio.run(
            call_review_tool_raw(
                "submit_confirmed_review",
                {},
                environment,
                mode="write",
                preview=preview
            )
        )
    )

    environment.clear()


if __name__ == "__main__":

    test_secure_review()
