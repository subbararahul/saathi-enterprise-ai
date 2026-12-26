
import asyncio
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
async def call_hr_tool(target_id, environment):

    server = StdioServerParameters(
        command=sys.executable,

        args=[
            str(BASE_DIR / "mcp_server.py")
        ],

        env=environment
    )

    try:

        async with Client(
            server,
            cache=None
        ) as client:

            result = await client.call_tool(
                "check_leave_balance",
                {
                    "target_id": target_id
                }
            )

            if result.is_error:

                return {
                    "ok": False,
                    "error": "MCP tool execution failed."
                }

            data = result.structured_content

            if not isinstance(data, dict):

                return {
                    "ok": False,
                    "error": "Invalid MCP response."
                }

            return data

    except Exception:

        return {
            "ok": False,
            "error": "MCP communication failed."
        }


# Public function used by agent.py
async def get_leave_balance_mcp(
    user_id,
    target_id=None
):

    try:

        environment = get_mcp_environment(
            user_id
        )

    except PermissionError:

        return {
            "ok": False,
            "error": "Invalid session or identity mismatch."
        }

    return await call_hr_tool(
        target_id,
        environment
    )


# Independent security tests
async def run_tests(user_id):

    print("\nTest 1: Authorized employee request")

    result = await get_leave_balance_mcp(
        user_id
    )

    print(result)


    print("\nTest 2: Unauthorized target employee")

    result = await get_leave_balance_mcp(
        user_id,
        "EMP002"
    )

    print(result)


    print("\nTest 3: Actor identity mismatch")

    result = await get_leave_balance_mcp(
        "EMP003"
    )

    print(result)


    print("\nTest 4: Missing session token")

    result = await call_hr_tool(
        None,
        {SESSION_ENV: ""}
    )

    print(result)


    print("\nTest 5: Invalid session token")

    fake_token = secrets.token_urlsafe(32)

    result = await call_hr_tool(
        None,
        {SESSION_ENV: fake_token}
    )

    print(result)


# Test the complete session lifecycle
def test_client():

    session = login_with_session()

    if session is None:
        return

    user = bind_session(session["token"])

    del session

    if user is None:
        return

    user_id = user["employee_id"]

    try:

        # Keep token in memory for revocation test
        environment = get_mcp_environment(
            user_id
        )

        asyncio.run(
            run_tests(user_id)
        )

    finally:

        revoked = close_session()

        print("\nSession revoked:", revoked)


    print("\nTest 6: Attempt access after logout")

    result = asyncio.run(
        call_hr_tool(
            None,
            environment
        )
    )

    print(result)

    environment.clear()


if __name__ == "__main__":

    test_client()
