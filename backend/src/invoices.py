"""
Invoices for system admins: a prefilled draft per school, and a PDF typeset from it on demand.
Also the public price list, which the home page shows from the same settings.
"""
from http import HTTPStatus
from io import BytesIO

from dependency_injector.wiring import Provide, inject
from flask import Blueprint, jsonify, make_response, request, send_file
from flask_jwt_extended import jwt_required

from container import Container
from src.permissions import Actor, actors_required
from src.repositories.school_repository import SchoolRepository
from src.repositories.team_repository import TeamRepository
from src.repositories.user_repository import UserRepository
from src.services import invoice_service as invoicing

invoice_api = Blueprint("invoice_api", __name__)


def _error(message: str, status: HTTPStatus, **extra):
    return make_response({"message": message, **extra}, status)


def _parse_school_id(raw) -> int:
    if isinstance(raw, bool):
        return 0
    try:
        return int(raw)
    except (TypeError, ValueError, OverflowError):  # OverflowError because json allows Infinity
        return 0


def _school_context(school_id: int, school_repo, user_repo, team_repo):
    school = school_repo.get_school_by_id(school_id) if school_id > 0 else None
    if school is None:
        return None

    config = invoicing.load_invoice_config()

    teachers = []
    for teacher in user_repo.get_teachers_by_school(int(school.Id)):
        first = (getattr(teacher, "Firstname", "") or "").strip()
        last = (getattr(teacher, "Lastname", "") or "").strip()
        teachers.append({
            "name": f"{first} {last}".strip(),
            "email": (getattr(teacher, "Email", "") or "").strip(),
        })

    member_counts: dict = {}
    for student in user_repo.get_students_for_school(int(school.Id)):
        team_id = int(getattr(student, "TeamId", 0) or 0)
        member_counts[team_id] = member_counts.get(team_id, 0) + 1

    teams = invoicing.summarize_teams(team_repo.get_teams_by_school(int(school.Id)), member_counts, config)
    contact = next((t["name"] for t in teachers if t["name"]), "")

    return {
        "school": school,
        "config": config,
        "teachers": teachers,
        "teams": teams,
        "defaults": invoicing.build_default_draft(school.Name, contact, teams, config),
    }


@invoice_api.route("/prices", methods=["GET"])
def get_price_list():
    # public, no login. the home page reads its prices from here
    try:
        prices = invoicing.load_price_list()
    except invoicing.InvoiceConfigError:
        # don't leak server paths here, admins see the real error on the invoice page
        return _error("Prices are unavailable.", HTTPStatus.INTERNAL_SERVER_ERROR)

    def rows(table):
        return [{"division": d, "price": invoicing.money_to_json(table[d])} for d in invoicing.DIVISIONS]

    return jsonify({
        "currencySymbol": prices["currency_symbol"],
        "inPerson": rows(prices["per_team"]["in_person"]),
        "virtual": rows(prices["per_team"]["virtual"]),
    })


@invoice_api.route("/draft", methods=["GET"])
@jwt_required()
@actors_required(Actor.SYSTEM_ADMIN)
@inject
def get_invoice_draft(
    school_repo: SchoolRepository = Provide[Container.school_repo],
    user_repo: UserRepository = Provide[Container.user_repo],
    team_repo: TeamRepository = Provide[Container.team_repo],
):
    try:
        context = _school_context(_parse_school_id(request.args.get("school_id")), school_repo, user_repo, team_repo)
    except invoicing.InvoiceConfigError as e:
        return _error(str(e), HTTPStatus.INTERNAL_SERVER_ERROR)
    if context is None:
        return _error("School not found.", HTTPStatus.NOT_FOUND)

    config = context["config"]
    return jsonify({
        "school": {"id": int(context["school"].Id), "name": context["school"].Name},
        "draft": context["defaults"],
        "meta": {
            "usingExampleConfig": config["is_example"],
            "latexAvailable": invoicing.latex_available(),
            "logoFound": config["logo_path"] is not None,
            "currencySymbol": config["pricing"]["currency_symbol"],
            "teachers": context["teachers"],
            "teams": context["teams"],
            "limits": {
                "fieldChars": invoicing.MAX_FIELD_CHARS,
                "bodyChars": invoicing.MAX_BODY_CHARS,
                "blockLines": invoicing.MAX_BLOCK_LINES,
                "items": invoicing.MAX_ITEMS,
                "quantity": invoicing.MAX_QUANTITY,
            },
        },
    })


def _render_from_request(school_repo, user_repo, team_repo):
    # shared by /pdf and /tex, returns (context, tex, None) or (None, None, error)
    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict):
        return None, None, _error("Request body must be a JSON object.", HTTPStatus.BAD_REQUEST)

    try:
        context = _school_context(_parse_school_id(body.get("school_id")), school_repo, user_repo, team_repo)
        if context is None:
            return None, None, _error("School not found.", HTTPStatus.NOT_FOUND)
        draft = invoicing.validate_draft(body.get("draft"), context["defaults"])
        tex = invoicing.render_tex(draft, context["config"])
    except invoicing.InvoiceValidationError as e:
        return None, None, _error(str(e), HTTPStatus.BAD_REQUEST, field=e.field)
    except invoicing.InvoiceConfigError as e:
        return None, None, _error(str(e), HTTPStatus.INTERNAL_SERVER_ERROR)
    return context, tex, None


@invoice_api.route("/pdf", methods=["POST"])
@jwt_required()
@actors_required(Actor.SYSTEM_ADMIN)
@inject
def download_invoice_pdf(
    school_repo: SchoolRepository = Provide[Container.school_repo],
    user_repo: UserRepository = Provide[Container.user_repo],
    team_repo: TeamRepository = Provide[Container.team_repo],
):
    # body is {school_id, draft}, draft only needs the fields the admin changed
    context, tex, error = _render_from_request(school_repo, user_repo, team_repo)
    if error is not None:
        return error

    try:
        pdf = invoicing.compile_pdf(tex, context["config"]["logo_path"])
    except invoicing.LatexUnavailableError:
        return _error(
            "PDF generation is unavailable: LaTeX is not installed on the server. "
            "Download the .tex source instead, or rebuild the backend image.",
            HTTPStatus.SERVICE_UNAVAILABLE,
        )
    except invoicing.InvoiceCompileError as e:
        return _error(str(e), HTTPStatus.INTERNAL_SERVER_ERROR, detail=e.log_tail)

    return send_file(
        BytesIO(pdf),
        mimetype="application/pdf",
        as_attachment=True,
        download_name=invoicing.invoice_filename(context["school"].Name, "pdf"),
    )


@invoice_api.route("/tex", methods=["POST"])
@jwt_required()
@actors_required(Actor.SYSTEM_ADMIN)
@inject
def download_invoice_tex(
    school_repo: SchoolRepository = Provide[Container.school_repo],
    user_repo: UserRepository = Provide[Container.user_repo],
    team_repo: TeamRepository = Provide[Container.team_repo],
):
    context, tex, error = _render_from_request(school_repo, user_repo, team_repo)
    if error is not None:
        return error

    return send_file(
        BytesIO(tex.encode("utf-8")),
        mimetype="application/x-tex",
        as_attachment=True,
        download_name=invoicing.invoice_filename(context["school"].Name, "tex"),
    )
