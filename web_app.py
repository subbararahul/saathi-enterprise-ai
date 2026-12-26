
import hmac
import secrets
import sqlite3

from flask import (
    Flask,
    render_template,
    request,
    redirect,
    url_for,
    session,
    make_response,
    abort
)

from session_manager import (
    authenticate_session,
    revoke_session,
    SESSION_LIFETIME
)

from session_context import (
    bind_session,
    get_active_user,
    clear_session_context,
    close_session
)

from audit_logger import (
    audit_logger,
    new_trace_id
)

from audit_viewer import can_view_audit


# 1. Create Flask application
app = Flask(__name__)


# Local development configuration
app.config.update(
    SECRET_KEY=secrets.token_hex(32),

    SESSION_COOKIE_NAME="saathi_csrf",

    SESSION_COOKIE_HTTPONLY=True,

    SESSION_COOKIE_SAMESITE="Strict",

    # Local HTTP development only
    SESSION_COOKIE_SECURE=False,

    MAX_CONTENT_LENGTH=16 * 1024,

    TRUSTED_HOSTS=[
        "127.0.0.1",
        "localhost"
    ]
)


AUTH_COOKIE = "saathi_auth"


# 2. Generate CSRF protection token
def csrf_token():

    if "csrf_token" not in session:

        session["csrf_token"] = (
            secrets.token_urlsafe(32)
        )

    return session["csrf_token"]


app.jinja_env.globals[
    "csrf_token"
] = csrf_token


# 3. Bind authenticated identity to each request
@app.before_request
def prepare_request():

    # Start with a clean execution context
    clear_session_context()

    # Retrieve opaque authentication token
    token = request.cookies.get(AUTH_COOKIE)

    if token:

        bind_session(token)

    # Validate all POST form submissions
    if request.method == "POST":

        expected = session.get(
            "csrf_token"
        )

        provided = request.form.get(
            "csrf_token"
        )

        if (
            not isinstance(expected, str)
            or not isinstance(provided, str)
            or not hmac.compare_digest(
                expected.encode(),
                provided.encode()
            )
        ):

            abort(400)


# 4. Clear execution context after each request
@app.teardown_request
def cleanup_request(error=None):

    clear_session_context()


# 5. Apply browser security headers
@app.after_request
def add_security_headers(response):

    response.headers["Cache-Control"] = (
        "no-store"
    )

    response.headers[
        "X-Content-Type-Options"
    ] = "nosniff"

    response.headers[
        "X-Frame-Options"
    ] = "DENY"

    response.headers[
        "Referrer-Policy"
    ] = "no-referrer"

    response.headers[
        "Content-Security-Policy"
    ] = (
        "default-src 'self'; "
        "style-src 'self'; "
        "script-src 'none'; "
        "img-src 'self' data:; "
        "object-src 'none'; "
        "base-uri 'none'; "
        "frame-ancestors 'none'; "
        "form-action 'self'"
    )

    return response


# 6. Helper to revoke abandoned sessions
def revoke_unused_session(token):

    try:

        return revoke_session(token)

    except sqlite3.Error:

        return False


# 7. Application root
@app.get("/")
def index():

    if get_active_user() is not None:

        return redirect(
            url_for("dashboard")
        )

    return redirect(
        url_for("login")
    )


# 8. Login page and authentication
@app.route(
    "/login",
    methods=["GET", "POST"]
)
def login():

    if get_active_user() is not None:

        return redirect(
            url_for("dashboard")
        )

    if request.method == "GET":

        return render_template(
            "login.html",
            error=None
        )

    employee_id = request.form.get(
        "employee_id",
        ""
    ).strip().upper()

    password = request.form.get(
        "password",
        ""
    )

    # Reuse existing authentication and throttling
    try:

        authenticated = authenticate_session(
            employee_id,
            password
        )

    except (sqlite3.Error, RuntimeError):

        return render_template(
            "login.html",
            error=(
                "Authentication service unavailable. "
                "Please try again later."
            )
        ), 503

    # Authentication failed
    if authenticated is None:

        return render_template(
            "login.html",
            error="Invalid employee ID or password."
        ), 401

    # Bind newly created authenticated session
    token = authenticated["token"]

    user = bind_session(token)

    if user is None:

        revoke_unused_session(token)

        return render_template(
            "login.html",
            error="Session validation failed."
        ), 503

    # Audit actual web session creation
    event_id = audit_logger.record(
        event_type="SESSION_STARTED",
        outcome="success",
        actor_id=user["employee_id"],
        actor_role=user["role"],
        trace_id=new_trace_id()
    )

    # Fail closed if session auditing fails
    if event_id is None:

        close_session()

        return render_template(
            "login.html",
            error="Security audit unavailable."
        ), 503

    # Replace the pre-login CSRF state
    session.clear()

    session["csrf_token"] = (
        secrets.token_urlsafe(32)
    )

    response = make_response(
        redirect(
            url_for("dashboard")
        )
    )

    # Store only the opaque session token
    response.set_cookie(
        AUTH_COOKIE,
        token,

        max_age=SESSION_LIFETIME,

        httponly=True,

        samesite="Strict",

        # Local HTTP development only
        secure=False,

        path="/"
    )

    return response


# 9. Protected dashboard
@app.get("/dashboard")
def dashboard():

    user = get_active_user()

    if user is None:

        response = make_response(
            redirect(
                url_for("login")
            )
        )

        response.delete_cookie(
            AUTH_COOKIE,
            path="/"
        )

        return response

    return render_template(
        "dashboard.html",
        user=user,
        audit_permission=can_view_audit(user)
    )


# 10. Logout
@app.post("/logout")
def logout():

    user = get_active_user()

    if user is None:

        session.clear()

        response = make_response(
            redirect(
                url_for("login")
            )
        )

        response.delete_cookie(
            AUTH_COOKIE,
            path="/"
        )

        return response

    # Revoke server-side session
    revoked = close_session()

    event_id = audit_logger.record(
        event_type="LOGOUT",

        outcome=(
            "success"
            if revoked
            else "failed"
        ),

        actor_id=user["employee_id"],

        actor_role=user["role"],

        trace_id=new_trace_id(),

        reason=(
            None
            if revoked
            else "security_service_unavailable"
        )
    )

    session.clear()

    if not revoked or event_id is None:

        response = make_response(
            render_template(
                "login.html",
                error=(
                    "Browser session cleared. "
                    "Session revocation or audit "
                    "could not be confirmed."
                )
            ),
            503
        )

    else:

        response = make_response(
            redirect(
                url_for("login")
            )
        )

    # Remove browser authentication cookie
    response.delete_cookie(
        AUTH_COOKIE,
        path="/"
    )

    return response


# 11. Register employee and manager workspace
from web_workspace import workspace

app.register_blueprint(workspace)


# 12. Register HR Security Centre
from web_audit_routes import security

app.register_blueprint(security)


# 13. Start local web server
if __name__ == "__main__":

    app.run(
        host="127.0.0.1",
        port=5000,
        debug=False,
        use_reloader=False,
        threaded=True
    )
