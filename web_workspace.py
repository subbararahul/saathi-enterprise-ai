from flask import (
    Blueprint,
    render_template,
    request,
    redirect,
    url_for,
    abort
)

from session_context import get_active_user

from audit_viewer import can_view_audit

from audit_context import (
    request_trace,
    record_request_event
)

from web_services import (
    ask_question,
    load_leave_balance
)

from web_leave import (
    begin_leave,
    finish_leave
)

from web_requests import load_leave_requests

from web_manager import (
    is_manager,
    load_team_requests
)

from web_review import (
    begin_review,
    finish_review
)


workspace = Blueprint(
    "workspace",
    __name__
)


# 1. Manager route authorization
def require_manager(event_type):

    user = get_active_user()

    if user is None:

        return None

    if not is_manager(user):

        with request_trace():

            record_request_event(
                user,
                event_type,
                "denied",
                "access_denied"
            )

        abort(
            403,
            description="Manager role required."
        )

    return user


# 2. AI assistant interface
@workspace.route(
    "/assistant",
    methods=["GET", "POST"]
)
def assistant():

    user = get_active_user()

    if user is None:

        return redirect(url_for("login"))

    result = None

    if request.method == "POST":

        question = request.form.get(
            "question",
            ""
        ).strip()

        result = ask_question(question)

        if get_active_user() != user:

            return redirect(url_for("login"))

    return render_template(
        "assistant.html",
        user=user,
        result=result
    )


# 3. Employee leave balance
@workspace.post("/balance")
def balance():

    user = get_active_user()

    if user is None:

        return redirect(url_for("login"))

    result = load_leave_balance()

    if get_active_user() != user:

        return redirect(url_for("login"))

    return render_template(
        "dashboard.html",
        user=user,
        audit_permission=can_view_audit(user),
        balance_result=result
    )


# 4. Leave application and preview
@workspace.route(
    "/leave",
    methods=["GET", "POST"]
)
def leave():

    user = get_active_user()

    if user is None:

        return redirect(url_for("login"))

    result = None

    if request.method == "POST":

        leave_type = request.form.get(
            "leave_type",
            ""
        )

        start_date = request.form.get(
            "start_date",
            ""
        )

        end_date = request.form.get(
            "end_date",
            ""
        )

        result = begin_leave(
            leave_type,
            start_date,
            end_date
        )

        if get_active_user() != user:

            return redirect(url_for("login"))

    return render_template(
        "leave.html",
        user=user,
        result=result,
        confirmation_attempted=False
    )


# 5. Confirm or cancel employee application
@workspace.post("/leave/confirm")
def leave_confirmation():

    user = get_active_user()

    if user is None:

        return redirect(url_for("login"))

    ticket = request.form.get(
        "ticket",
        ""
    )

    action = request.form.get(
        "action",
        ""
    )

    result = finish_leave(
        ticket,
        action
    )

    if get_active_user() != user:

        return redirect(url_for("login"))

    return render_template(
        "leave.html",
        user=user,
        result=result,
        confirmation_attempted=True
    )


# 6. My leave requests
@workspace.get("/requests")
def leave_requests():

    user = get_active_user()

    if user is None:

        return redirect(url_for("login"))

    result = load_leave_requests()

    if get_active_user() != user:

        return redirect(url_for("login"))

    return render_template(
        "requests.html",
        user=user,
        result=result
    )


# 7. Manager dashboard
@workspace.route(
    "/manager",
    methods=["GET", "POST"]
)
def manager():

    user = require_manager(
        "LEAVE_TRACK"
    )

    if user is None:

        return redirect(url_for("login"))

    team_result = None

    if request.method == "POST":

        employee_id = request.form.get(
            "employee_id",
            ""
        )

        team_result = load_team_requests(
            employee_id
        )

        if get_active_user() != user:

            return redirect(url_for("login"))

    return render_template(
        "manager.html",
        user=user,
        team_result=team_result,
        review_result=None
    )


# 8. Prepare manager decision
@workspace.post("/manager/review")
def manager_review():

    user = require_manager(
        "LEAVE_REVIEW_PREVIEW"
    )

    if user is None:

        return redirect(url_for("login"))

    request_id = request.form.get(
        "request_id",
        ""
    )

    decision = request.form.get(
        "decision",
        ""
    )

    review_result = begin_review(
        request_id,
        decision
    )

    if get_active_user() != user:

        return redirect(url_for("login"))

    return render_template(
        "manager.html",
        user=user,
        team_result=None,
        review_result=review_result
    )


# 9. Confirm or cancel manager decision
@workspace.post("/manager/review/confirm")
def manager_confirmation():

    user = require_manager(
        "LEAVE_REVIEW_CONFIRMATION"
    )

    if user is None:

        return redirect(url_for("login"))

    ticket = request.form.get(
        "ticket",
        ""
    )

    action = request.form.get(
        "action",
        ""
    )

    review_result = finish_review(
        ticket,
        action
    )

    if get_active_user() != user:

        return redirect(url_for("login"))

    return render_template(
        "manager.html",
        user=user,
        team_result=None,
        review_result=review_result
    )