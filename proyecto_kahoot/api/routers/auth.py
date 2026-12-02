from django.contrib.auth import authenticate
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from ninja import Router
from ninja.errors import HttpError

from restapi.host_auth import create_host_token
from restapi.models import User

from ..authentication import HostTokenAuth
from ..schemas import AuthOut, LoginIn, OkOut, RegisterIn, UserOut


auth_router = Router(tags=["auth"])


@auth_router.post("/register", response=AuthOut)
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
    token = create_host_token(user)
    return {"token": token, "user": UserOut.from_orm(user)}


@auth_router.post("/login", response=AuthOut)
def login(request, payload: LoginIn):
    user = authenticate(request, username=payload.username, password=payload.password)
    if user is None:
        raise HttpError(401, "Invalid credentials")

    token = create_host_token(user)
    return {"token": token, "user": UserOut.from_orm(user)}


@auth_router.post("/logout", response=OkOut, auth=HostTokenAuth())
def logout(request):
    request.auth.delete()
    return {"ok": True}


@auth_router.get("/me", response=UserOut, auth=HostTokenAuth())
def me(request):
    return UserOut.from_orm(request.user)
