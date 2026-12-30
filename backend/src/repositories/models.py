from sqlalchemy import CheckConstraint, Column, Integer, String, Boolean, UniqueConstraint, Text, DateTime
from sqlalchemy.orm import relationship
from sqlalchemy.sql.schema import ForeignKey
from sqlalchemy.types import Date
from sqlalchemy.sql import func

from src.repositories.database import db


class Projects(db.Model):
    __tablename__ = "Projects"
    Id = Column(Integer, primary_key=True, autoincrement=True, unique=True)
    Name = Column(String, nullable=False)
    Language = Column(String, nullable=False)
    Type = Column(String, nullable=False)
    Division = Column(String(5), nullable=False, default="Blue")
    DescriptionText = Column(String)
    OrderIndex = Column(Integer)
    GoldProblemType = Column(String(20), nullable=False, default="normal")
    Submissions = relationship('Submissions')
    solutionpath = Column(String)
    AsnDescriptionPath = Column(String)
    AdditionalFilePath = Column(String)

    __table_args__ = (
        CheckConstraint("Division IN ('Blue', 'Gold')", name='chk_projects_division'),
    )


class Submissions(db.Model):
    __tablename__ = "Submissions"
    Id = Column(Integer, primary_key=True)
    OutputFilepath = Column(String, nullable=False)
    CodeFilepath = Column(String, nullable=False)
    IsPassing = Column(Boolean, nullable=False)
    Time = Column(Date, nullable=False)
    TeamId = Column(Integer, ForeignKey('Teams.Id'), nullable=False)
    StudentId = Column(Integer, ForeignKey('StudentUsers.Id'), nullable=False)
    ProjectId = Column(Integer, ForeignKey('Projects.Id'), nullable=False)
    TestCaseResults = Column(String)


class LoginAttempts(db.Model):
    __tablename__ = "LoginAttempts"
    Id = Column(Integer, primary_key=True)
    Time = Column(Date)
    IPAddress = Column(String, nullable=False)
    Email = Column(String(256), nullable=False)


class Testcases(db.Model):
    __tablename__ = "Testcases"
    Id = Column(Integer, primary_key=True, autoincrement=True)
    ProjectId = Column(Integer, ForeignKey('Projects.Id'))
    Name = Column(String)
    Description = Column(String)
    input = Column(String)
    Output = Column(String)
    Hidden = Column(Boolean, default=False)


class Schools(db.Model):
    __tablename__ = "Schools"
    Id = Column(Integer, primary_key=True, autoincrement=True)
    Name = Column(String(256), nullable=False, unique=True)


class Teams(db.Model):
    __tablename__ = "Teams"
    Id = Column(Integer, primary_key=True, autoincrement=True)
    SchoolId = Column(Integer, ForeignKey('Schools.Id'), nullable=False)
    TeamNumber = Column(Integer, nullable=False)
    Name = Column(String(45), nullable=False)
    Division = Column(String(5))
    IsOnline = Column(Boolean, default=False)

    __table_args__ = (
        CheckConstraint("Division IN ('Blue', 'Gold', 'Eagle')", name='chk_teams_division'),
        UniqueConstraint('SchoolId', 'TeamNumber', name='uq_teams_school_teamnumber'),
    )

class AdminUsers(db.Model):
    __tablename__ = "AdminUsers"
    Id = Column(Integer, primary_key=True, autoincrement=True)
    Firstname = Column(String)
    Lastname = Column(String)
    Email = Column(String(256), unique=True, nullable=False)
    SchoolId = Column(Integer, ForeignKey('Schools.Id'), nullable=True)  # NULL for system or competition admins
    PasswordHash = Column(String(255))
    IsLocked = Column(Boolean, default=False)
    Role = Column(Integer, nullable=False, default=0)  # 0 teacher, 1 system admin, 2 competition admin



class CompetitionAdminDivisions(db.Model):
    """Which divisions a competition admin (AdminUsers.Role == 2) covers."""
    __tablename__ = "CompetitionAdminDivisions"
    Id = Column(Integer, primary_key=True, autoincrement=True)
    AdminId = Column(Integer, ForeignKey('AdminUsers.Id', ondelete='CASCADE'), nullable=False)
    Division = Column(String(5), nullable=False)  # 'Blue' | 'Gold' | 'Eagle' (case-sensitive in SQL)
    __table_args__ = (
    UniqueConstraint('AdminId', 'Division', name='uq_admin_division'),
    CheckConstraint("Division IN ('Blue', 'Gold', 'Eagle')", name='chk_cad_division'),
    )


class StudentUsers(db.Model):
    __tablename__ = "StudentUsers"
    Id = Column(Integer, primary_key=True, autoincrement=True)
    EmailHash = Column(String(64), unique=True, nullable=False)  # sha256 hex
    TeacherId = Column(Integer, ForeignKey('AdminUsers.Id'), nullable=False)
    SchoolId = Column(Integer, ForeignKey('Schools.Id'), nullable=False)
    TeamId = Column(Integer, ForeignKey('Teams.Id'), nullable=False)
    MemberId = Column(Integer, nullable=True)
    PasswordHash = Column(String(255))
    IsLocked = Column(Boolean, default=False)

    __table_args__ = (
        UniqueConstraint('TeamId', 'MemberId', name='uq_studentusers_team_member'),
    )

class HelpRequests(db.Model):
    __tablename__ = "HelpRequests"

    Id = Column(Integer, primary_key=True, autoincrement=True)
    StudentId = Column(Integer, ForeignKey('StudentUsers.Id'), nullable=True)
    TeacherId = Column(Integer, ForeignKey('AdminUsers.Id'), nullable=True)
    ProblemId = Column(Integer, ForeignKey('Projects.Id'), nullable=True)
    Reason = Column(String(255), nullable=False)
    Description = Column(Text, nullable=False)
    Status = Column(Integer, default=0, nullable=False)
    CurrentAdminId = Column(Integer, ForeignKey('AdminUsers.Id'), nullable=True)
    CreatedAt = Column(DateTime, default=func.now(), nullable=False)
    CompletedAt = Column(DateTime, nullable=True)


class HelpRequestMessages(db.Model):
    __tablename__ = "HelpRequestMessages"

    Id = Column(Integer, primary_key=True, autoincrement=True)
    HelpRequestId = Column(Integer, ForeignKey('HelpRequests.Id'), nullable=False)
    SenderType = Column(String(16), nullable=False)
    StudentId = Column(Integer, ForeignKey('StudentUsers.Id'), nullable=True)
    AdminId = Column(Integer, ForeignKey('AdminUsers.Id'), nullable=True)
    Body = Column(Text, nullable=False)
    CreatedAt = Column(DateTime, nullable=False, server_default=func.now())


class EagleTeamMessages(db.Model):
    __tablename__ = "EagleTeamMessages"
    Id = Column(Integer, primary_key=True, autoincrement=True)
    TeamId = Column(Integer, ForeignKey("Teams.Id"), nullable=False)
    SenderType = Column(String(16), nullable=False)
    StudentId = Column(Integer, ForeignKey("StudentUsers.Id"), nullable=True)
    AdminId = Column(Integer, ForeignKey("AdminUsers.Id"), nullable=True)
    Body = Column(Text, nullable=False)
    CreatedAt = Column(DateTime, nullable=False, server_default=func.now())


class TeamProjectStats(db.Model):
    __tablename__ = "TeamProjectStats"
    Id = Column(Integer, primary_key=True, autoincrement=True)
    TeamId = Column(Integer, ForeignKey('Teams.Id'), nullable=False)
    ProjectId = Column(Integer, ForeignKey('Projects.Id'), nullable=False)
    Attempts = Column(Integer, nullable=False, default=0)
    Solved = Column(Boolean, nullable=False, default=False)
    AcceptedTimeMinutes = Column(Integer, nullable=True)
    CurrentSubmissionId = Column(Integer, nullable=False)

    __table_args__ = (
        UniqueConstraint('TeamId', 'ProjectId', name='teamprojectstats_team_project_unique'),
    )


class ScoreboardSnapshots(db.Model):
    __tablename__ = "ScoreboardSnapshots"
    Id = Column(Integer, primary_key=True, autoincrement=True)
    Division = Column(String(5), nullable=False)
    IsOnline = Column(Boolean, nullable=False)
    Minute = Column(Integer, nullable=False)
    TimeStamp = Column(DateTime, nullable=False)
    Payload = Column(Text, nullable=False)

    __table_args__ = (
        UniqueConstraint('Division', 'IsOnline', 'Minute', name='scoreboardsnapshots_division_online_minute_unique'),
        CheckConstraint("Division IN ('Blue', 'Gold', 'Eagle')", name='chk_scoreboardsnapshots_division'),
    )


class GoldDivision(db.Model):
    __tablename__ = "GoldDivision"

    Id = Column(Integer, primary_key=True, autoincrement=True)
    Link = Column(String(255), nullable=False)
    DocLink = Column(String(1000), nullable=True)
    StudentId = Column(Integer, ForeignKey('StudentUsers.Id'), nullable=False)
    ProjectId = Column(Integer, ForeignKey('Projects.Id'), nullable=False)
    SubmittedAt = Column(DateTime)
    Points = Column(Integer)
    Feedback = Column(String)
    AdminGraderId = Column(Integer, ForeignKey('AdminUsers.Id'), nullable=True)
    RegradeRequestedAt = Column(DateTime, nullable=True)
    RegradeRequestedByStudentId = Column(
        Integer,
        ForeignKey('StudentUsers.Id'),
        nullable=True,
    )

class SchoolTshirtOrders(db.Model):
    """Shirt counts per size for one school (one row per school)."""
    __tablename__ = "SchoolTshirtOrders"
    SchoolId = Column(Integer, ForeignKey('Schools.Id', ondelete='CASCADE'), primary_key=True)
    Small = Column(Integer, nullable=False, default=0)
    Medium = Column(Integer, nullable=False, default=0)
    Large = Column(Integer, nullable=False, default=0)
    XLarge = Column(Integer, nullable=False, default=0)
<<<<<<< HEAD
    UpdatedAt = Column(DateTime, nullable=False, server_default=func.now(), onupdate=func.now())
=======
    UpdatedAt = Column(DateTime, nullable=False, server_default=func.now(), onupdate=func.now())
>>>>>>> roles
