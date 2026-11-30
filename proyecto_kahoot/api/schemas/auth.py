from ninja import Schema
from pydantic import Field


class CsrfOut(Schema):
    csrfToken: str


class LoginIn(Schema):
    username: str
    password: str


class RegisterIn(Schema):
    username: str = Field(min_length=1, max_length=80)
    display_name: str = Field(min_length=10, max_length=200)
    password: str


class UserOut(Schema):
    id: int
    username: str
    display_name: str


class OkOut(Schema):
    ok: bool
