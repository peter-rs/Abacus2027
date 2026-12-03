import string
from flask import Blueprint, request, jsonify
from flask_jwt_extended import jwt_required, current_user
from dependency_injector.wiring import inject, Provide
from container import Container

from src.permissions import Actor, actors_required
from src.constants import StaffRole
from src.repositories.school_repository import SchoolRepository
from src.repositories.user_repository import UserRepository
from src.repositories.models import AdminUsers, Teams
from src.constants import get_division_team_caps, get_division_member_limits

school_api = Blueprint("school_api", __name__)

def teacher_id_for_school(school_id: int) -> int | None:
    teacher = (
        AdminUsers.query
        .filter_by(SchoolId=int(school_id), Role=StaffRole.TEACHER.value)
        .order_by(AdminUsers.Id.asc())
        .first()
    )
    return int(teacher.Id) if teacher else None
    
@school_api.route("/config/divisions", methods=["GET"])
@jwt_required()
@actors_required(Actor.TEACHER, Actor.SYSTEM_ADMIN)
def get_division_config():
    return jsonify(
        {
            "teamCaps": get_division_team_caps(),
            "memberLimits": get_division_member_limits(),
        }
    )

@school_api.route("/public/all", methods=["GET"])
@inject
def public_get_schools(
    school_repo: SchoolRepository = Provide[Container.school_repo],
):
    """
    Public endpoint: lists all schools for the registration flow.
    Returns: [{"id": <id>, "name": "<school name>"}]
    """
    hasTeams = request.args.get("hasTeams", type=bool) or False
    if hasTeams:
        schools = school_repo.get_all_schools_with_teams()
    else:
        schools = school_repo.get_all_schools()
    return jsonify([{"id": s.Id, "name": s.Name} for s in schools])

@school_api.route("/all", methods=["GET"])
@jwt_required()
@inject
def get_schools(
    school_repo: SchoolRepository = Provide[Container.school_repo],
):
    """
    Returns the schools visible to the current user.

    Default behavior:
      - AdminUsers: returns their single school (based on SchoolId)
      - StudentUsers: returns their single school (based on SchoolId)

    Optional behavior:
      - If query param all=true and the user is an admin, return all schools
        (useful for an admin dashboard, if you want it).
    """
    wants_all = (request.args.get("all") or "").lower() == "true"

    # Both AdminUsers and StudentUsers have SchoolId in the new schema.
    school_id = getattr(current_user, "SchoolId", None)

    if school_id is None:
        return jsonify([])

    # Allow admins to request all schools if desired.
    if wants_all and school_repo.is_admin_user(current_user):
        schools = school_repo.get_all_schools()
        # Teacher is derived from AdminUsers where Role==0 and SchoolId matches.
        payload = []
        for s in schools:
            teacher = (
                AdminUsers.query
                .filter_by(SchoolId=int(s.Id), Role=StaffRole.TEACHER.value)
                .order_by(AdminUsers.Id.asc())
                .first()
            )
            payload.append(
                {
                    "id": s.Id,
                    "name": s.Name,
                    "teacherId": int(teacher.Id) if teacher else None,
                }
            )
        return jsonify(payload)

    school = school_repo.get_school_by_id(int(school_id))
    if not school:
        return jsonify([])

    return jsonify([{"id": school.Id, "name": school.Name, "teacherId": teacher_id_for_school(int(school.Id))}])


@school_api.route("/me", methods=["GET"])
@jwt_required()
@inject
def get_my_school(
    school_repo: SchoolRepository = Provide[Container.school_repo],
):
    """
    Returns the current user's school as a single object.
    """
    school_id = getattr(current_user, "SchoolId", None)
    if school_id is None:
        return jsonify({}), 404

    school = school_repo.get_school_by_id(int(school_id))
    if not school:
        return jsonify({}), 404

    return jsonify({"id": school.Id, "name": school.Name, "teacherId": teacher_id_for_school(int(school.Id))})

@school_api.route("/admin/summary", methods=["GET"])
@jwt_required()
@actors_required(Actor.SYSTEM_ADMIN)
@inject
def admin_school_summary(
    school_repo: SchoolRepository = Provide[Container.school_repo],
    user_repo: UserRepository = Provide[Container.user_repo],
):
    """
    Admin-only (Role 1) endpoint: returns summary rows for all schools:
      - teachers assigned to the school
      - in-person team count
      - in-person student count
      - virtual team count
      - virtual student count
      - team and student counts for each division, split by in-person vs virtual
    """
    schools = school_repo.get_all_schools()
    payload = []

    for s in schools:
        teachers = user_repo.get_teachers_by_school(int(s.Id))
        teacher_data = []
        for t in teachers:
            teacher_id = int(getattr(t, "Id", 0) or 0)
            first = (getattr(t, "Firstname", "") or "").strip()
            last = (getattr(t, "Lastname", "") or "").strip()
            name = (f"{first} {last}").strip() or None
            email = (getattr(t, "Email", None) or "").strip() or None
            teacher_data.append({"id": teacher_id, "name": name, "email": email})

        teams = Teams.query.filter_by(SchoolId=int(s.Id)).all()

        division_team_counts = {"Blue": 0, "Gold": 0, "Eagle": 0}
        virtual_division_team_counts = {"Blue": 0, "Gold": 0, "Eagle": 0}
        team_meta_by_id = {}

        for team in teams:
            division = (getattr(team, "Division", "") or "").strip()
            is_online = bool(getattr(team, "IsOnline", False))

            team_meta_by_id[int(team.Id)] = {
                "division": division,
                "isOnline": is_online,
            }

            if division not in division_team_counts:
                continue

            if is_online:
                virtual_division_team_counts[division] += 1
            else:
                division_team_counts[division] += 1

        students = user_repo.get_students_for_school(int(s.Id))

        division_student_counts = {"Blue": 0, "Gold": 0, "Eagle": 0}
        virtual_division_student_counts = {"Blue": 0, "Gold": 0, "Eagle": 0}
        in_person_student_count = 0
        virtual_student_count = 0

        for st in students:
            tid = getattr(st, "TeamId", None)
            if tid is None:
                continue

            try:
                tid_int = int(tid)
            except Exception:
                continue

            if tid_int <= 0:
                continue

            team_meta = team_meta_by_id.get(tid_int)
            if not team_meta:
                continue

            division = team_meta.get("division")
            is_online = bool(team_meta.get("isOnline", False))

            if division not in division_student_counts:
                continue

            if is_online:
                virtual_division_student_counts[division] += 1
                virtual_student_count += 1
            else:
                division_student_counts[division] += 1
                in_person_student_count += 1

        payload.append(
            {
                "id": int(s.Id),
                "name": getattr(s, "Name", "") or "",
                "teachers": teacher_data,
                "teamCount": sum(division_team_counts.values()),
                "studentCount": in_person_student_count,
                "virtualTeamCount": sum(virtual_division_team_counts.values()),
                "virtualStudentCount": virtual_student_count,
                "divisions": {
                    "Blue": {
                        "teamCount": division_team_counts["Blue"],
                        "studentCount": division_student_counts["Blue"],
                    },
                    "Gold": {
                        "teamCount": division_team_counts["Gold"],
                        "studentCount": division_student_counts["Gold"],
                    },
                    "Eagle": {
                        "teamCount": division_team_counts["Eagle"],
                        "studentCount": division_student_counts["Eagle"],
                    },
                },
                "virtualDivisions": {
                    "Blue": {
                        "teamCount": virtual_division_team_counts["Blue"],
                        "studentCount": virtual_division_student_counts["Blue"],
                    },
                    "Gold": {
                        "teamCount": virtual_division_team_counts["Gold"],
                        "studentCount": virtual_division_student_counts["Gold"],
                    },
                    "Eagle": {
                        "teamCount": virtual_division_team_counts["Eagle"],
                        "studentCount": virtual_division_student_counts["Eagle"],
                    },
                },
            }
        )

    payload.sort(key=lambda x: (x.get("name") or "").lower())
    return jsonify(payload)

@school_api.route("/id/<int:school_id>", methods=["GET"])
@jwt_required()
@inject
def get_school_name_from_id(
    school_id: int,
    school_repo: SchoolRepository = Provide[Container.school_repo],
):
    """
    Matches the old shape from /id/<class_id>, but for schools.
    Returns: [{"name": "<school name>"}]
    """
    name = school_repo.get_school_name_with_id(school_id)
    return jsonify([{"name": name}])