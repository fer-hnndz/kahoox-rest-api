from django.contrib.auth import authenticate
from django.contrib.auth import login as django_login
from django.contrib.auth import logout as django_logout
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.middleware.csrf import get_token
from ninja import Router
from ninja.errors import HttpError
from ninja.security import django_auth

from restapi.models import User

from ..schemas import CsrfOut, LoginIn, OkOut, RegisterIn, UserOut


auth_router = Router(tags=["auth"])


@auth_router.get("/csrf", response=CsrfOut)
def csrf(request):
    return {"csrfToken": get_token(request)}


@auth_router.post("/register", response=UserOut)
def register(request, payload: RegisterIn):
    if User.objects.filter(username=payload.username).exists():
        raise HttpError(409, "Username already taken")

    candidate = User(username=payload.username, display_name=payload.display_name)
    try:
        validate_password(payload.password, user=candidate)
    except ValidationError as exc:
        raise HttpError(422, "; ".join(exc.messages))

    user = User.objects.create_user(
        username=payload.username,
        display_name=payload.display_name,
        password=payload.password,
    )
    django_login(request, user)
    return UserOut.from_orm(user)


@auth_router.post("/login", response=UserOut)
def login(request, payload: LoginIn):
    user = authenticate(request, username=payload.username, password=payload.password)
    if user is None:
        raise HttpError(401, "Invalid credentials")
    django_login(request, user)
    return UserOut.from_orm(user)


@auth_router.post("/logout", response=OkOut)
def logout(request):
    django_logout(request)
    return {"ok": True}


@auth_router.get("/me", response=UserOut, auth=django_auth)
def me(request):
    return UserOut.from_orm(request.user)
