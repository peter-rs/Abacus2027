from http import HTTPStatus

from dependency_injector.wiring import Provide, inject
from flask import Blueprint, jsonify, make_response, request
from flask_jwt_extended import jwt_required

from container import Container
from src.constants import MAX_TSHIRTS_PER_SIZE, parse_count
from src.permissions import Actor, actors_required, is_system_admin, school_id_of
from src.repositories.tshirt_repository import TSHIRT_SIZES, TshirtRepository
from src.repositories.school_repository import SchoolRepository

tshirts_api = Blueprint("tshirts_api", __name__)


def _error(message: str, status: HTTPStatus):
    return make_response({"message": message}, status)


def _school_for_request(school_repo: SchoolRepository, body: dict):
    """
    Teachers always get their own school. System admins name one with school_id.
    Returns (school, None) or (None, error response).
    """
    if is_system_admin():
        raw = body.get("school_id", request.args.get("school_id"))
        try:
            school_id = int(raw)
        except (TypeError, ValueError):
            return None, _error("school_id is required.", HTTPStatus.NOT_ACCEPTABLE)
    else:
        school_id = school_id_of()

    school = school_repo.get_school_by_id(school_id) if school_id else None
    if school is None:
        return None, _error("School not found.", HTTPStatus.NOT_FOUND)
    return school, None


@tshirts_api.route("", methods=["GET"])
@jwt_required()
@actors_required(Actor.TEACHER, Actor.SYSTEM_ADMIN)
@inject
def get_tshirts(
    school_repo: SchoolRepository = Provide[Container.school_repo],
    tshirt_repo: TshirtRepository = Provide[Container.tshirt_repo],
):
    """The school's shirt counts. Zeros until the school saves something."""
    school, error = _school_for_request(school_repo, {})
    if error:
        return error

    shirts = tshirt_repo.get_tshirts(school.Id)
    return jsonify(
        {
            "school_id": school.Id,
            "school_name": school.Name,
            "tshirts": {size.lower(): shirts[size] for size in TSHIRT_SIZES},
        }
    )


@tshirts_api.route("", methods=["PUT"])
@jwt_required()
@actors_required(Actor.TEACHER, Actor.SYSTEM_ADMIN)
@inject
def save_tshirts(
    school_repo: SchoolRepository = Provide[Container.school_repo],
    tshirt_repo: TshirtRepository = Provide[Container.tshirt_repo],
):
    """Body: small, medium, large, xlarge (whole numbers, 0 to MAX_TSHIRTS_PER_SIZE each)."""
    body = request.get_json(silent=True) or {}
    school, error = _school_for_request(school_repo, body)
    if error:
        return error

    counts = {}
    for size in TSHIRT_SIZES:
        value = parse_count(body.get(size.lower()), MAX_TSHIRTS_PER_SIZE)
        if value is None:
            return _error(
                f"{size.lower()} must be a whole number from 0 to {MAX_TSHIRTS_PER_SIZE}.",
                HTTPStatus.NOT_ACCEPTABLE,
            )
        counts[size] = value

    saved = tshirt_repo.save_tshirts(school.Id, counts)
    return jsonify({"message": "T-shirt counts saved.", "tshirts": {s.lower(): saved[s] for s in TSHIRT_SIZES}})
