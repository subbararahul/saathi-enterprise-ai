
import asyncio
import json
import secrets
import sys

from uuid import uuid4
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


# Internal MCP call
async def call_confirmed_leave_tool(
    preview,
    request_id,
    environment
):

    server = StdioServerParameters(

        command=sys.executable,

        args=[
            str(BASE_DIR / "leave_mcp_server.py"),
            "--request-id",
            request_id,
            "--preview-json",
            json.dumps(preview)
        ],

        env=environment
    )

    try:

        async with Client(
            server,
            cache=None
        ) as client:

            result = await client.call_tool(
                "submit_confirmed_leave",
                {}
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
                "Check request status before retrying."
            )
        }


# Authenticated MCP wrapper
async def call_leave_server(
    user_id,
    preview,
    request_id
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

    return await call_confirmed_leave_tool(
        preview,
        request_id,
        environment
    )


# Public function used by leave_workflow.py
def submit_leave_via_mcp(
    user_id,
    preview,
    request_id,
    confirmed=False
):

    # Human confirmation is mandatory
    if confirmed is not True:

        return {
            "ok": False,
            "message": "Application cancelled."
        }

    print("Calling authenticated leave tool via MCP...")

    return asyncio.run(
        call_leave_server(
            user_id,
            preview,
            request_id
        )
    )


# Independent security tests
def test_secure_leave():

    session = login_with_session()

    if session is None:
        return

    user = bind_session(session["token"])

    del session

    if user is None:
        return

    user_id = user["employee_id"]

    request_id = str(uuid4())

    # Deliberately invalid preview for safe negative tests
    preview = {
        "employee_id": "EMP003"
    }

    try:

        environment = get_mcp_environment(
            user_id
        )

        print("\nTest 1: No confirmation")

        print(
            submit_leave_via_mcp(
                user_id,
                preview,
                request_id,
                confirmed=False
            )
        )


        print("\nTest 2: Actor identity mismatch")

        print(
            submit_leave_via_mcp(
                "EMP003",
                preview,
                request_id,
                confirmed=True
            )
        )


        print("\nTest 3: Missing session token")

        print(
            asyncio.run(
                call_confirmed_leave_tool(
                    preview,
                    request_id,
                    {SESSION_ENV: ""}
                )
            )
        )


        print("\nTest 4: Invalid session token")

        print(
            asyncio.run(
                call_confirmed_leave_tool(
                    preview,
                    request_id,
                    {
                        SESSION_ENV:
                        secrets.token_urlsafe(32)
                    }
                )
            )
        )


        print("\nTest 5: Preview belongs to another user")

        print(
            asyncio.run(
                call_confirmed_leave_tool(
                    preview,
                    request_id,
                    environment
                )
            )
        )

    finally:

        print(
            "\nSession revoked:",
            close_session()
        )


    print("\nTest 6: Access after logout")

    print(
        asyncio.run(
            call_confirmed_leave_tool(
                preview,
                request_id,
                environment
            )
        )
    )

    environment.clear()


if __name__ == "__main__":

    test_secure_leave()
