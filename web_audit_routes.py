from flask import (
    Blueprint,
    render_template,
    request,
    redirect,
    url_for,
    abort
)

from session_context import get_active_user

from audit_context import request_trace

from audit_logger import (
    ALLOWED_EVENTS,
    ALLOWED_OUTCOMES
)

from audit_viewer import (
    can_view_audit,
    record_audit_access
)

from web_audit import load_audit_report


security = Blueprint(
    "security",
    __name__
)


# 1. Make audit permission available to all templates
@security.app_context_processor
def inject_audit_permission():

    return {
        "can_view_audit": can_view_audit
    }


# 2. HR Security Centre
@security.route(
    "/audit",
    methods=["GET", "POST"]
)
def audit_dashboard():

    user = get_active_user()

    # Authentication
    if user is None:

        return redirect(
            url_for("login")
        )

    # Explicit auditor authorization
    if not can_view_audit(user):

        with request_trace():

            record_audit_access(
                user=user,
                outcome="denied",
                reason="access_denied"
            )

        abort(
            403,
            description="Audit permission required."
        )

    # Default report
    mode = "summary"

    value = ""

    # Retrieve submitted filter
    if request.method == "POST":

        mode = request.form.get(
            "mode",
            ""
        )

        value = request.form.get(
            "value",
            ""
        )

    # Retrieve authorized audit report
    report = load_audit_report(
        mode,
        value
    )

    # Revalidate identity before disclosure
    current_user = get_active_user()

    if (
        current_user != user
        or not can_view_audit(current_user)
    ):

        return redirect(
            url_for("login")
        )

    return render_template(
        "audit.html",
        user=user,
        report=report,
        allowed_events=sorted(
            ALLOWED_EVENTS
        ),
        allowed_outcomes=sorted(
            ALLOWED_OUTCOMES
        )
    )