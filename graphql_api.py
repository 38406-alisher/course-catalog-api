import os
from collections import defaultdict
from datetime import datetime
from typing import Annotated

import strawberry
from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.orm import Session
from strawberry.dataloader import DataLoader
from strawberry.extensions import (
    DisableIntrospection,
    MaxAliasesLimiter,
    MaxTokensLimiter,
    QueryDepthLimiter,
)
from strawberry.fastapi import BaseContext, GraphQLRouter
from strawberry.permission import BasePermission
from strawberry.schema import Schema
from strawberry.types import Info

import services
from auth import can_access_student, get_optional_user
from db import get_db
from models import Course, Enrollment, Student, User

IS_PROD = os.getenv("ENV", "dev").lower() == "prod"


class SafeSchema(Schema):
    def process_errors(self, errors, execution_context=None):
        super().process_errors(errors, execution_context)
        if IS_PROD:
            for err in errors:
                if not isinstance(err.original_error, ValueError):
                    err.message = "Internal server error"


def validate_limit(limit: int) -> None:
    if limit < 1 or limit > 100:
        raise ValueError("limit must be between 1 and 100")


def batch_loader(db: Session, column, many: bool = False) -> DataLoader:
    """Gathers keys in one pass and loads all rows with a single IN (...) query."""
    model = column.class_

    async def load(keys: list) -> list:
        rows = db.scalars(select(model).where(column.in_(keys))).all()
        groups = defaultdict(list)
        for row in rows:
            groups[getattr(row, column.key)].append(row)
        if many:
            return [groups[key] for key in keys]
        return [groups[key][0] if groups[key] else None for key in keys]

    return DataLoader(load_fn=load)


class Context(BaseContext):
    """Per request: the session, the user, and the loaders live for one request."""

    def __init__(self, db: Session, user: User | None):
        super().__init__()
        self.db = db
        self.user = user
        self.course = batch_loader(db, Course.id)
        self.student = batch_loader(db, Student.id)
        self.enrollments_of_course = batch_loader(db, Enrollment.course_id, many=True)
        self.enrollments_of_student = batch_loader(db, Enrollment.student_id, many=True)


def get_context(
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[User | None, Depends(get_optional_user)],
) -> Context:
    return Context(db, user)


class IsAuthenticated(BasePermission):
    message = "Authentication required"

    def has_permission(self, source, info: Info, **kwargs) -> bool:
        return info.context.user is not None


class IsAdmin(BasePermission):
    message = "Admin role required"

    def has_permission(self, source, info: Info, **kwargs) -> bool:
        user = info.context.user
        return user is not None and user.role == "admin"


class IsSelfOrAdmin(BasePermission):
    """For Student fields: source is the student row itself."""

    message = "Not allowed to read this field"

    def has_permission(self, source, info: Info, **kwargs) -> bool:
        user = info.context.user
        return user is not None and can_access_student(user, int(source.id))


@strawberry.type(name="User")
class UserType:
    id: strawberry.ID
    email: str
    role: str


@strawberry.type(name="Course")
class CourseType:
    id: strawberry.ID
    title: str
    description: str
    credits: int
    is_elective: bool
    likes: int
    level: str

    @strawberry.field
    async def enrollments(self, info: Info) -> list["EnrollmentType"]:
        return await info.context.enrollments_of_course.load(self.id)


@strawberry.type(name="Student")
class StudentType:
    id: strawberry.ID
    name: str
    email: str | None = strawberry.field(permission_classes=[IsSelfOrAdmin])

    @strawberry.field
    async def enrollments(self, info: Info) -> list["EnrollmentType"]:
        return await info.context.enrollments_of_student.load(int(self.id))


@strawberry.type(name="Enrollment")
class EnrollmentType:
    id: strawberry.ID
    enrolled_at: datetime
    course_id: strawberry.Private[str]
    student_id: strawberry.Private[int]

    @strawberry.field
    async def course(self, info: Info) -> CourseType:
        return await info.context.course.load(self.course_id)

    @strawberry.field
    async def student(self, info: Info) -> StudentType:
        return await info.context.student.load(self.student_id)


@strawberry.type
class UserError:
    code: str
    message: str


@strawberry.input
class EnrollInput:
    course_id: strawberry.ID
    student_id: strawberry.ID


@strawberry.type
class EnrollPayload:
    enrollment: EnrollmentType | None = None
    user_errors: list[UserError] = strawberry.field(default_factory=list)


@strawberry.type
class LikePayload:
    course: CourseType | None = None
    user_errors: list[UserError] = strawberry.field(default_factory=list)


def as_user_errors(err: services.ServiceError) -> list[UserError]:
    return [UserError(code=err.code, message=err.message)]


@strawberry.type
class Query:
    @strawberry.field
    def courses(self, info: Info, limit: int = 20) -> list[CourseType]:
        validate_limit(limit)
        stmt = select(Course).order_by(Course.likes.desc(), Course.id).limit(limit)
        return info.context.db.scalars(stmt).all()

    @strawberry.field
    def course(self, info: Info, id: strawberry.ID) -> CourseType | None:
        return info.context.db.get(Course, id)
        
    @strawberry.field(permission_classes=[IsAuthenticated])
    def me(self, info: Info) -> UserType:
        return info.context.user

    @strawberry.field(permission_classes=[IsAdmin])
    def students(self, info: Info, limit: int = 20) -> list[StudentType]:
        validate_limit(limit)
        stmt = select(Student).order_by(Student.id).limit(limit)
        return info.context.db.scalars(stmt).all()

    @strawberry.field
    def student(self, info: Info, id: strawberry.ID) -> StudentType | None:
        return info.context.db.get(Student, int(id))

    @strawberry.field
    def enrollments(self, info: Info, limit: int = 20) -> list[EnrollmentType]:
        validate_limit(limit)
        stmt = select(Enrollment).order_by(Enrollment.id).limit(limit)
        return info.context.db.scalars(stmt).all()


@strawberry.type
class Mutation:
    @strawberry.mutation(permission_classes=[IsAuthenticated])
    def enroll(self, info: Info, input: EnrollInput) -> EnrollPayload:
        if not can_access_student(info.context.user, int(input.student_id)):
            return EnrollPayload(
                user_errors=[UserError(code="FORBIDDEN", message="You can enroll only yourself")]
            )
        try:
            enrollment = services.enroll(
                info.context.db, str(input.course_id), int(input.student_id)
            )
            return EnrollPayload(enrollment=enrollment)
        except services.ServiceError as err:
            return EnrollPayload(user_errors=as_user_errors(err))

    @strawberry.mutation
    def like_course(self, info: Info, id: strawberry.ID) -> LikePayload:
        try:
            course = services.like_course(info.context.db, str(id))
            return LikePayload(course=course)
        except services.ServiceError as err:
            return LikePayload(user_errors=as_user_errors(err))


extensions = [
    QueryDepthLimiter(max_depth=5),
    MaxAliasesLimiter(max_alias_count=10),
    MaxTokensLimiter(max_token_count=500),
]
if IS_PROD:
    extensions.append(DisableIntrospection())

schema = SafeSchema(
    query=Query,
    mutation=Mutation,
    extensions=extensions,
)
graphql_app = GraphQLRouter(schema, context_getter=get_context)