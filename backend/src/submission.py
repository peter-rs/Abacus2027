from datetime import datetime
import json
import os
import zipfile
from io import BytesIO

from flask import Blueprint, jsonify, make_response, request, send_file
from http import HTTPStatus
from tap.parser import Parser
from flask_jwt_extended import current_user, jwt_required
from dependency_injector.wiring import inject, Provide
from openpyxl import Workbook

from container import Container
from src.permissions import Actor, actors_required, can_view_submission, is_student, is_system_admin, is_teacher
from src.repositories.database import db
from src.repositories.models import (
    Testcases,
    StudentUsers,
    Teams,
    AdminUsers,
    HelpRequests,
    HelpRequestMessages,
)
from src.repositories.project_repository import ProjectRepository
from src.repositories.school_repository import SchoolRepository
from src.repositories.submission_repository import SubmissionRepository
from src.repositories.team_repository import TeamRepository
from src.repositories.user_repository import UserRepository

ui_clicks_log = "/tabot-files/project-files/code_view_clicks.log"

submission_api = Blueprint('submission_api', __name__)


def is_help_request_admin() -> bool:
    return is_system_admin()


def can_access_help_request(req) -> bool:
    if req is None:
        return False

    if is_help_request_admin():
        return True

    if is_student():
        return int(getattr(req, "StudentId", 0) or 0) == int(getattr(current_user, "Id", 0) or 0)

    if is_teacher():
        return int(getattr(req, "TeacherId", 0) or 0) == int(getattr(current_user, "Id", 0) or 0)

    return False

def get_help_request_message_sender_role(message, req):
    if message is None or req is None:
        return None

    admin_id = int(getattr(message, "AdminId", 0) or 0)
    student_id = int(getattr(message, "StudentId", 0) or 0)

    if (
        student_id > 0 and
        student_id == int(getattr(req, "StudentId", 0) or 0)
    ) or (
        admin_id > 0 and
        admin_id == int(getattr(req, "TeacherId", 0) or 0)
    ):
        return "requester"

    return "staff"


def derive_help_request_stage(req, latest_message):
    status = int(getattr(req, "Status", 0) or 0)

    if status == 2:
        return "resolved"

    if status == 3:
        return "canceled"

    if status == 0:
        return "waiting_for_admin"

    latest_sender_role = get_help_request_message_sender_role(latest_message, req)
    if latest_sender_role == "staff":
        return "awaiting_requester_reply"

    return "awaiting_admin_reply"

def serialize_help_request_message(message, req, user_repo: UserRepository):
    admin_id = int(getattr(message, "AdminId", 0) or 0)
    student_id = int(getattr(message, "StudentId", 0) or 0)

    sender_name = "Student"
    if admin_id > 0:
        admin = user_repo.get_user(admin_id)
        if admin and getattr(admin, "Firstname", None) and getattr(admin, "Lastname", None):
            sender_name = f"{admin.Firstname} {admin.Lastname}"
        else:
            sender_name = "Admin"

    sender_role = get_help_request_message_sender_role(message, req) or "staff"

    return {
        "id": int(getattr(message, "Id", 0) or 0),
        "senderType": "admin" if admin_id > 0 else "student",
        "senderRole": sender_role,
        "senderName": sender_name,
        "body": str(getattr(message, "Body", "") or "").strip(),
        "createdAt": getattr(message, "CreatedAt", None).isoformat() if getattr(message, "CreatedAt", None) else None,
    }


def convert_tap_to_json(file_path, role, current_level, hasLVLSYSEnabled):
    # New grader writes JSON directly (testcases.json). If so, pass it through.
    try:
        if str(file_path or "").lower().endswith(".json"):
            with open(file_path, "r", encoding="utf-8", errors="replace") as f:
                obj = json.load(f) or {}
            return json.dumps(obj, sort_keys=True, indent=4)
    except Exception:
        # Fall back to TAP parsing below for legacy outputs
        pass

    parser = Parser()
    test = []
    final = {}

    def sanitize_yaml_block(yaml_block: dict) -> dict:
        new_yaml = (yaml_block or {}).copy()
        return new_yaml

    def parse_suite(yaml_block: dict) -> int:
        try:
            return int((yaml_block or {}).get("suite", 0))
        except (TypeError, ValueError):
            return 0

    for line in parser.parse_file(file_path):
        if line.category != "test":
            continue
        if line.yaml_block is None:
            continue

        yaml_clean = sanitize_yaml_block(line.yaml_block)

        # Levels disabled: return tests as-is
        if not hasLVLSYSEnabled:
            test.append({
                'skipped': line.skip,
                'passed': line.ok,
                'test': yaml_clean
            })
            continue

        suite_req = parse_suite(yaml_clean)

        if current_level >= suite_req:
            test.append({
                'skipped': line.skip,
                'passed': line.ok,
                'test': yaml_clean
            })
        else:
            locked_yaml = {
                "name": yaml_clean.get("name", ""),
                "description": yaml_clean.get("description", ""),
                "suite": suite_req,
                "locked": True
            }
            test.append({
                'skipped': "",
                'passed': "",
                'test': locked_yaml
            })

    final["results"] = test
    return json.dumps(final, sort_keys=True, indent=4)


@submission_api.route('/student_submit_status', methods=['GET'])
@jwt_required()
@inject
def get_student_submit_status(
    submission_repo: SubmissionRepository = Provide[Container.submission_repo],
    project_repo: ProjectRepository = Provide[Container.project_repo],
):
    if not is_student():
        return make_response({'message': 'Unauthorized'}, HTTPStatus.FORBIDDEN)

    project_id = request.args.get("project_id", type=int)
    if project_id is None or project_id <= 0:
        return make_response({'message': 'project_id is required'}, HTTPStatus.BAD_REQUEST)

    project = project_repo.get_selected_project(project_id)
    if not project:
        return make_response({'message': 'Project not found'}, HTTPStatus.NOT_FOUND)

    team_id = int(getattr(current_user, "TeamId", 0) or 0)
    if team_id <= 0:
        return make_response({'message': 'No team is associated with this account'}, HTTPStatus.BAD_REQUEST)

    remaining_seconds = submission_repo.get_team_cooldown_remaining_seconds(
        team_id,
        120,
    )

    return make_response(jsonify({
        "canSubmit": remaining_seconds <= 0,
        "cooldownRemainingSeconds": remaining_seconds,
    }), HTTPStatus.OK)


@submission_api.route('/testcaseerrors', methods=['GET'])
@jwt_required()
@inject
def get_testcase_errors(submission_repo: SubmissionRepository = Provide[Container.submission_repo]):
    submission_id_raw = request.args.get("id", type=int)
    if submission_id_raw is None:
        return make_response("Missing submission ID", HTTPStatus.BAD_REQUEST)
    submission_id = int(submission_id_raw)

    submission = submission_repo.get_submission_by_submission_id(submission_id)
    if not submission:
        return make_response("Submission not found", HTTPStatus.NOT_FOUND)

    project_id = getattr(submission, "Project", None)
    if project_id is None:
        return make_response("Submission missing project association", HTTPStatus.INTERNAL_SERVER_ERROR)

    output = convert_tap_to_json(submission.OutputFilepath, 1 if is_system_admin() else 0, 0, False)
    # Attach hidden flags from DB Testcases table (source of truth)
    try:
        obj = json.loads(output) if isinstance(output, str) else (output or {})
        results = obj.get("results", None) if isinstance(obj, dict) else None
        if isinstance(results, list) and int(project_id) != -1:
            tcs = Testcases.query.filter(Testcases.ProjectId == int(project_id)).all()
            hidden_by_name = {
                (str(getattr(tc, "Name", "") or "").strip().lower()): bool(getattr(tc, "Hidden", False))
                for tc in (tcs or [])
            }

            for r in results:
                if not isinstance(r, dict):
                    continue
                name = None
                if isinstance(r.get("name"), str):
                    name = r.get("name")
                elif isinstance(r.get("test"), dict) and isinstance(r["test"].get("name"), str):
                    name = r["test"]["name"]

                key = (str(name or "").strip().lower())
                is_hidden = hidden_by_name.get(key, False)

                # New grader/UI reads r.hidden; legacy reads r.test.hidden
                r["hidden"] = is_hidden
                if isinstance(r.get("test"), dict):
                    r["test"]["hidden"] = is_hidden

            if not is_system_admin():
                for r in results:
                    if not isinstance(r, dict) or not bool(r.get("hidden", False)):
                        continue

                    if "shortDiff" in r:
                        r["shortDiff"] = ""
                    if "longDiff" in r:
                        r["longDiff"] = ""
                    if "shortDiffSameAsLong" in r:
                        r["shortDiffSameAsLong"] = True

                    if isinstance(r.get("test"), dict) and "output" in r["test"]:
                        r["test"]["output"] = []

            output = json.dumps(obj, sort_keys=True, indent=4)
    except Exception:
        pass

    return make_response(output, HTTPStatus.OK)


@submission_api.route('/codefinder', methods=['GET'])
@jwt_required()
@inject
def codefinder(
    submission_repo: SubmissionRepository = Provide[Container.submission_repo],
    user_repo: UserRepository = Provide[Container.user_repo],
):
    submission_id_raw = request.args.get("id", type=int)
    if submission_id_raw is None:
        return make_response("Missing submission ID", HTTPStatus.BAD_REQUEST)
    submission_id = int(submission_id_raw)

    fmt = (request.args.get("format", "") or "").strip().lower()
    want_json = fmt in ("json", "view", "preview")

    if not can_view_submission(submission_repo.get_submission_by_submission_id(submission_id)):
        return make_response("Unauthorized", HTTPStatus.FORBIDDEN)

    code_output = submission_repo.get_code_path_by_submission_id(submission_id)
    if not code_output:
        return make_response("Code output not found for submission", HTTPStatus.NOT_FOUND)

    if want_json:
        files_payload = []
        if not os.path.isdir(code_output):
            with open(code_output, 'r', encoding='utf-8', errors='replace') as f:
                files_payload.append({"name": os.path.basename(code_output), "content": f.read()})
        else:
            allowed_exts = {".py", ".java"}
            names = sorted(os.listdir(code_output), key=lambda n: (n != "Main.java", n.lower()))
            for name in names:
                full = os.path.join(code_output, name)
                if not os.path.isfile(full):
                    continue
                _, ext = os.path.splitext(name)
                if ext.lower() not in allowed_exts:
                    continue
                with open(full, 'r', encoding='utf-8', errors='replace') as f:
                    files_payload.append({"name": name, "content": f.read()})
        resp = make_response(json.dumps({"files": files_payload}), HTTPStatus.OK)
        resp.headers["Content-Type"] = "application/json; charset=utf-8"
        resp.headers["Cache-Control"] = "no-store"
        return resp

    # Download mode
    if not os.path.isdir(code_output):
        resp = send_file(
            code_output,
            as_attachment=True,
            download_name=os.path.basename(code_output),
        )
        resp.headers["Cache-Control"] = "no-store"
        resp.headers["Access-Control-Expose-Headers"] = "Content-Disposition"
        return resp

    # If it's a directory, zip all relevant source files and return the zip
    allowed_exts = {".py", ".java"}
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as z:
        names = sorted(os.listdir(code_output), key=lambda n: (n != "Main.java", n.lower()))
        for name in names:
            full = os.path.join(code_output, name)
            if not os.path.isfile(full):
                continue
            _, ext = os.path.splitext(name)
            if ext.lower() not in allowed_exts:
                continue
            z.write(full, arcname=name)
    buf.seek(0)

    zip_name = f"submission_{submission_id}.zip"
    resp = send_file(
        buf,
        mimetype="application/zip",
        as_attachment=True,
        download_name=zip_name,
    )
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["Access-Control-Expose-Headers"] = "Content-Disposition"
    return resp


@submission_api.route('/log_ui', methods=['POST'])
@jwt_required()
def log_ui_click():
    data = request.get_json(silent=True) or {}
    submission_id = data.get('id', -1)
    action = str(data.get('action', '')).strip()
    started_state = data.get('started_state', None)
    switched_to = data.get('switched_to', None)

    username = getattr(current_user, 'Username', None) or 'unknown'
    role = getattr(current_user, 'Role', None) or 0

    ts = datetime.now().strftime('%Y-%m-%d %H:%M:%S')

    log_path = ui_clicks_log
    os.makedirs(os.path.dirname(log_path), exist_ok=True)

    line = f"{ts} | user:{username} | role:{role} | submission:{submission_id} | action:{action}"
    if action == 'Diff Finder':
        line += f" | switched_to:{bool(switched_to)} | started:{bool(started_state)}"
    line += "\n"

    with open(log_path, 'a', encoding='utf-8') as f:
        f.write(line)
    return make_response({'status': 'logged'}, HTTPStatus.CREATED)


@submission_api.route('/problem-review', methods=['GET'])
@jwt_required()
@inject
def problem_review(
    submission_repo: SubmissionRepository = Provide[Container.submission_repo],
    project_repo: ProjectRepository = Provide[Container.project_repo],
    school_repo: SchoolRepository = Provide[Container.school_repo],
    team_repo: TeamRepository = Provide[Container.team_repo],
    user_repo: UserRepository = Provide[Container.user_repo],
):
    if not is_system_admin():
        return make_response("Not Authorized", HTTPStatus.UNAUTHORIZED)

    project_id_raw = (request.args.get("project_id") or "").strip()
    if not project_id_raw.isdigit():
        return make_response(jsonify({"message": "Invalid project_id"}), HTTPStatus.BAD_REQUEST)

    project_id = int(project_id_raw)
    project = project_repo.get_selected_project(project_id)
    if project is None:
        return make_response(jsonify({"message": "Project not found"}), HTTPStatus.NOT_FOUND)

    submissions = submission_repo.get_all_submissions_for_project(project_id) or []
    ordered_submissions = sorted(
        submissions,
        key=lambda sub: getattr(sub, "Time", None) or datetime.min,
        reverse=True,
    )

    latest_by_team = {}
    submission_counts_by_team = {}
    for submission in ordered_submissions:
        team_id = int(getattr(submission, "Team", 0) or 0)
        if team_id <= 0:
            continue
        submission_counts_by_team[team_id] = submission_counts_by_team.get(team_id, 0) + 1
        if team_id not in latest_by_team:
            latest_by_team[team_id] = submission

    project_division = str(getattr(project, "Division", "blue") or "blue").strip().capitalize()
    teams_query = Teams.query
    if project_division in {"Blue", "Gold", "Eagle"}:
        teams_query = teams_query.filter(Teams.Division == project_division)

    teams_in_class = (
        teams_query
        .order_by(Teams.SchoolId.asc(), Teams.TeamNumber.asc(), Teams.Id.asc())
        .all()
    )

    rows = []
    for team in teams_in_class:
        team_id = int(getattr(team, "Id", 0) or 0)
        school_id = int(getattr(team, "SchoolId", 0) or 0)
        submission = latest_by_team.get(team_id)
        submitted_at = getattr(submission, "Time", None) if submission else None
        school = school_repo.get_school_by_id(school_id) if school_id > 0 else None

        rows.append({
            "teamId": team_id,
            "schoolId": school_id,
            "submissionId": int(getattr(submission, "Id", 0) or 0) if submission else 0,
            "schoolName": str(getattr(school, "Name", "") or "Unknown School").strip(),
            "teamName": str(getattr(team, "Name", "") or f"Team {team_id}").strip(),
            "status": (
                "notsubmitted"
                if submission is None
                else ("passed" if bool(getattr(submission, "IsPassing", False)) else "failed")
            ),
            "submittedAt": submitted_at.isoformat() if submitted_at else "",
            "submittedAtLabel": submitted_at.strftime("%x %X") if submitted_at else "N/A",
            "totalSubmissionCount": submission_counts_by_team.get(team_id, 0),
        })

    rows.sort(key=lambda row: (row["schoolName"].lower(), row["teamName"].lower()))

    return make_response(jsonify({
        "projectId": project_id,
        "projectName": str(getattr(project, "Name", "") or "").strip(),
        "rows": rows,
    }), HTTPStatus.OK)


@submission_api.route('/data', methods=['GET'])
@jwt_required()
@inject
def get_submission_data(
    submission_repo: SubmissionRepository = Provide[Container.submission_repo],
    user_repo: UserRepository = Provide[Container.user_repo],
    project_repo: ProjectRepository = Provide[Container.project_repo],
    school_repo: SchoolRepository = Provide[Container.school_repo],
    team_repo: TeamRepository = Provide[Container.team_repo],
):
    submission_id_raw = request.args.get("id", type=int)
    if submission_id_raw is None:
        return make_response("Missing submission ID", HTTPStatus.BAD_REQUEST)
    submission_id = int(submission_id_raw)

    submission = submission_repo.get_submission_by_submission_id(submission_id)
    if not submission:
        return make_response("Submission not found", HTTPStatus.NOT_FOUND)

    user_status = user_repo.get_user_status()
    role = "admin" if is_system_admin() else (user_status or "student")

    if not can_view_submission(submission):
        return make_response("Unauthorized", HTTPStatus.FORBIDDEN)

    user_id = int(getattr(submission, "User", 0) or 0)
    project_id = int(getattr(submission, "Project", 0) or 0)
    team_id = int(getattr(submission, "Team", 0) or 0)

    if not user_id or not project_id or not team_id:
        return make_response(
            jsonify({"message": "Submission has missing associations"}),
            HTTPStatus.INTERNAL_SERVER_ERROR
        )

    student = user_repo.get_student_by_id(user_id)
    if not student:
        return make_response(jsonify({"message": "User associated with submission not found"}), HTTPStatus.INTERNAL_SERVER_ERROR)

    school_id = int(getattr(student, "SchoolId", 0) or 0)
    if not school_id:
        return make_response(jsonify({"message": "School associated with submission not found"}), HTTPStatus.INTERNAL_SERVER_ERROR)

    project = project_repo.get_selected_project(project_id)
    school = school_repo.get_school_by_id(school_id)
    team = team_repo.get_team_by_id(team_id)

    data = {
        "id": submission_id,
        "userId": user_id,
        "role": role,
        "project": {"id": project_id, "name": (getattr(project, "Name", "") or "").strip()},
        "school": {"id": school_id, "name": (getattr(school, "Name", "") or "").strip()},
        "team": {"id": team_id, "name": (getattr(team, "Name", "") or "").strip()},
        "memberId": getattr(student, "MemberId", None),
        "time": getattr(submission, "Time", "").strftime("%x %X") if getattr(submission, "Time", None) else "",
    }
    return make_response(jsonify(data), HTTPStatus.OK)


@submission_api.route('/help-request', methods=['POST'])
@jwt_required()
@actors_required(Actor.STUDENT, Actor.TEACHER, Actor.SYSTEM_ADMIN)
@inject
def create_help_request(
    submission_repo: SubmissionRepository = Provide[Container.submission_repo]
):

    data = request.get_json(silent=True) or {}
    problem_id = data.get("problemId")
    description = data.get("description")
    reason = data.get("reason")

    if not reason or not description:
        return make_response(jsonify({'message': 'Reason, and description are required'}), HTTPStatus.BAD_REQUEST)

    new_id = submission_repo.create_help_request(
        student_id=current_user.Id if is_student() else None,
        teacher_id=current_user.Id if not is_student() else None,
        problem_id=problem_id if problem_id else None,
        description=description,
        reason=reason
    )

    return make_response(jsonify({'message': 'Help request submitted!', 'id': new_id}), HTTPStatus.CREATED)


@submission_api.route('/help-request/<int:request_id>', methods=['PUT'])
@jwt_required()
@inject
def update_help_request(
    request_id: int,
    submission_repo: SubmissionRepository = Provide[Container.submission_repo]
):

    data = request.get_json(silent=True) or {}
    new_status = data.get("status")

    if new_status not in [0, 1, 2, 3]:
        return make_response(jsonify({'message': 'Invalid status code. Must be 0, 1, 2, or 3.'}), HTTPStatus.BAD_REQUEST)

    current_request = HelpRequests.query.get(request_id)
    if not current_request:
        return make_response(jsonify({'message': 'Help request not found'}), HTTPStatus.NOT_FOUND)

    is_request_admin = is_help_request_admin()
    is_request_owner = can_access_help_request(current_request) and not is_request_admin

    if not (is_request_admin or is_request_owner):
        return make_response(jsonify({'message': 'Not Authorized'}), HTTPStatus.UNAUTHORIZED)

    current_status = int(getattr(current_request, 'Status', 0) or 0)

    if new_status in [0, 1, 2] and not is_request_admin:
        return make_response(jsonify({'message': 'Only admins can set this status.'}), HTTPStatus.UNAUTHORIZED)

    if new_status == 3 and not is_request_owner:
        return make_response(jsonify({'message': 'Only the original requester can cancel this request.'}), HTTPStatus.UNAUTHORIZED)

    if new_status == 1:
        if current_status == 3:
            return make_response(jsonify({'message': 'Conflict: Student already canceled this request.'}), HTTPStatus.CONFLICT)
        if current_status != 0:
            return make_response(jsonify({'message': 'Conflict: Another admin has already claimed this.'}), HTTPStatus.CONFLICT)

    elif new_status == 2:
        if current_status == 3:
            return make_response(jsonify({'message': 'Conflict: Student canceled this request.'}), HTTPStatus.CONFLICT)
        if current_status != 1:
            return make_response(jsonify({'message': 'Conflict: Cannot resolve a request that is not in progress.'}), HTTPStatus.CONFLICT)

    current_request.Status = new_status

    if new_status == 0:
        current_request.CurrentAdminId = None
        current_request.CompletedAt = None
    elif new_status == 1:
        current_request.CurrentAdminId = current_user.Id
        current_request.CompletedAt = None
    elif new_status in [2, 3]:
        if is_request_admin and getattr(current_request, "CurrentAdminId", None) is None:
            current_request.CurrentAdminId = current_user.Id
        current_request.CompletedAt = datetime.utcnow()

    db.session.commit()

    return make_response(jsonify({'message': 'Status updated successfully'}), HTTPStatus.OK)


@submission_api.route('/help-request/<int:request_id>/messages', methods=['GET'])
@jwt_required()
@inject
def get_help_request_messages(
    request_id: int,
    user_repo: UserRepository = Provide[Container.user_repo],
):
    req = HelpRequests.query.get(request_id)
    if not req:
        return make_response(jsonify({'message': 'Help request not found'}), HTTPStatus.NOT_FOUND)

    if not can_access_help_request(req):
        return make_response(jsonify({'message': 'Not Authorized'}), HTTPStatus.UNAUTHORIZED)

    messages = (
        HelpRequestMessages.query
        .filter(HelpRequestMessages.HelpRequestId == request_id)
        .order_by(HelpRequestMessages.CreatedAt.asc(), HelpRequestMessages.Id.asc())
        .all()
    )

    payload = [serialize_help_request_message(message, req, user_repo) for message in messages]
    return make_response(jsonify(payload), HTTPStatus.OK)


@submission_api.route('/help-request/<int:request_id>/messages', methods=['POST'])
@jwt_required()
def create_help_request_message(request_id: int):
    req = HelpRequests.query.get(request_id)
    if not req:
        return make_response(jsonify({'message': 'Help request not found'}), HTTPStatus.NOT_FOUND)

    if not can_access_help_request(req):
        return make_response(jsonify({'message': 'Not Authorized'}), HTTPStatus.UNAUTHORIZED)

    if int(getattr(req, "Status", 0) or 0) in [2, 3]:
        return make_response(jsonify({'message': 'Cannot reply to a closed request. Reopen it first.'}), HTTPStatus.CONFLICT)

    data = request.get_json(silent=True) or {}
    body = str(data.get("body", "") or "").strip()
    if body == "":
        return make_response(jsonify({'message': 'Message body is required.'}), HTTPStatus.BAD_REQUEST)

    if is_help_request_admin() and int(getattr(req, "Status", 0) or 0) == 0:
        req.Status = 1
        req.CurrentAdminId = current_user.Id
        req.CompletedAt = None

    message = HelpRequestMessages(
        HelpRequestId=request_id,
        SenderType='student' if is_student() else 'admin',
        StudentId=current_user.Id if is_student() else None,
        AdminId=current_user.Id if not is_student() else None,
        Body=body,
    )
    db.session.add(message)
    db.session.commit()

    return make_response(jsonify({'message': 'Reply sent successfully.'}), HTTPStatus.CREATED)


@submission_api.route('/help-requests', methods=['GET'])
@jwt_required()
@inject
def get_all_help_requests(
    submission_repo: SubmissionRepository = Provide[Container.submission_repo],
    user_repo: UserRepository = Provide[Container.user_repo],
    team_repo: TeamRepository = Provide[Container.team_repo],
    project_repo: ProjectRepository = Provide[Container.project_repo],
    school_repo: SchoolRepository = Provide[Container.school_repo],
):
    if not is_system_admin():
        return make_response(jsonify({'message': 'Not Authorized'}), HTTPStatus.UNAUTHORIZED)

    requests = submission_repo.get_all_help_requests()

    payload = []
    for req in requests:
        latest_message = (
            HelpRequestMessages.query
            .filter(HelpRequestMessages.HelpRequestId == getattr(req, "Id", 0))
            .order_by(HelpRequestMessages.CreatedAt.desc(), HelpRequestMessages.Id.desc())
            .first()
        )
        message_count = (
            HelpRequestMessages.query
            .filter(HelpRequestMessages.HelpRequestId == getattr(req, "Id", 0))
            .count()
        )

        student_id = int(getattr(req, "StudentId", 0) or 0)
        teacher_id = int(getattr(req, "TeacherId", 0) or 0)

        teacher = user_repo.get_user(teacher_id) if teacher_id > 0 else None
        student = user_repo.get_student_by_id(student_id)

        team_id = int(getattr(student, "TeamId", 0) or 0) if student else 0
        team = team_repo.get_team_by_id(team_id) if team_id > 0 else None
        project = project_repo.get_selected_project(getattr(req, "ProblemId", None)) if getattr(req, "ProblemId", None) else None
        teacher_firstname = teacher.Firstname if teacher else None
        teacher_lastname = teacher.Lastname if teacher else None
        adminId = getattr(req, "CurrentAdminId", None)
        admin = user_repo.get_user(adminId) if adminId else None
        admin_firstname = admin.Firstname if admin else None
        admin_lastname = admin.Lastname if admin else None
        schoolId = int(getattr(team, "SchoolId", 0) or 0) if team else teacher.SchoolId if teacher else 0
        school = school_repo.get_school_by_id(schoolId) if schoolId > 0 else None

        payload.append({
            "id": getattr(req, "Id", 0),
            "studentId": student_id,
            "teacherId": teacher_id,
            "teamDivision": str(getattr(team, "Division", "") or "").strip(),
            "teamName": f"{teacher_firstname} {teacher_lastname}" if teacher_firstname and teacher_lastname else str(getattr(team, "Name", "") or f"Team {team_id}").strip(),
            "teamSchool": str(school.Name if school else "") if school else None,
            "problemName": getattr(project, "Name", None) if project else None,
            "reason": str(getattr(req, "Reason", "") or "").strip(),
            "description": str(getattr(req, "Description", "") or "").strip(),
            "status": getattr(req, "Status", 0),
            "adminName": f"{admin_firstname} {admin_lastname}" if admin_firstname and admin_lastname else None,
            "createdAt": req.CreatedAt.isoformat() if getattr(req, "CreatedAt", None) else None,
            "completedAt": req.CompletedAt.isoformat() if getattr(req, "CompletedAt", None) else None,
            "lastMessagePreview": str(getattr(latest_message, "Body", "") or "").strip()[:140] if latest_message else None,
            "lastMessageAt": latest_message.CreatedAt.isoformat() if latest_message and getattr(latest_message, "CreatedAt", None) else None,
            "lastMessageSenderRole": get_help_request_message_sender_role(latest_message, req),
            "conversationStage": derive_help_request_stage(req, latest_message),
            "messageCount": message_count,
        })

    return make_response(jsonify(payload), HTTPStatus.OK)


@submission_api.route('/my-help-requests', methods=['GET'])
@jwt_required()
@actors_required(Actor.STUDENT, Actor.TEACHER, Actor.SYSTEM_ADMIN)
@inject
def get_my_help_requests(
    submission_repo: SubmissionRepository = Provide[Container.submission_repo],
    project_repo: ProjectRepository = Provide[Container.project_repo],
    user_repo: UserRepository = Provide[Container.user_repo],
):

    requests = submission_repo.get_student_help_requests(
        current_user.Id if is_student() else None,
        current_user.Id if not is_student() else None
    )

    payload = []
    for req in requests:
        latest_message = (
            HelpRequestMessages.query
            .filter(HelpRequestMessages.HelpRequestId == getattr(req, "Id", 0))
            .order_by(HelpRequestMessages.CreatedAt.desc(), HelpRequestMessages.Id.desc())
            .first()
        )
        message_count = (
            HelpRequestMessages.query
            .filter(HelpRequestMessages.HelpRequestId == getattr(req, "Id", 0))
            .count()
        )

        project = project_repo.get_selected_project(getattr(req, "ProblemId", None)) if getattr(req, "ProblemId", None) else None
        adminId = getattr(req, "CurrentAdminId", None)
        admin = user_repo.get_user(adminId) if adminId else None
        admin_firstname = admin.Firstname if admin else None
        admin_lastname = admin.Lastname if admin else None
        payload.append({
            "id": getattr(req, "Id", 0),
            "problemName": getattr(project, "Name", None) if project else None,
            "reason": str(getattr(req, "Reason", "") or "").strip(),
            "description": str(getattr(req, "Description", "") or "").strip(),
            "status": getattr(req, "Status", 0),
            "adminName": f"{admin_firstname} {admin_lastname}" if admin_firstname and admin_lastname else None,
            "createdAt": req.CreatedAt.isoformat() if getattr(req, "CreatedAt", None) else None,
            "completedAt": req.CompletedAt.isoformat() if getattr(req, "CompletedAt", None) else None,
            "lastMessagePreview": str(getattr(latest_message, "Body", "") or "").strip()[:140] if latest_message else None,
            "lastMessageAt": latest_message.CreatedAt.isoformat() if latest_message and getattr(latest_message, "CreatedAt", None) else None,
            "lastMessageSenderRole": get_help_request_message_sender_role(latest_message, req),
            "conversationStage": derive_help_request_stage(req, latest_message),
            "messageCount": message_count,
        })

    return make_response(jsonify(payload), HTTPStatus.OK)