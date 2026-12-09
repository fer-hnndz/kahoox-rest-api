from django.contrib.auth import authenticate
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from ninja import Router
from ninja.errors import HttpError

from restapi.host_auth import create_host_token
from restapi.models import HostToken, User

from ..authentication import HostTokenAuth
from ..schemas import (
    AuthOut,
    ChangePasswordIn,
    LoginIn,
    OkOut,
    RegisterIn,
    UserOut,
    UserUpdateIn,
)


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


@auth_router.post("/refresh", response=AuthOut, auth=HostTokenAuth())
def refresh_token(request):
    old_token = request.auth
    new_token = create_host_token(request.user)
    old_token.delete()
    return {"token": new_token, "user": UserOut.from_orm(request.user)}


@auth_router.delete("/me", response=OkOut, auth=HostTokenAuth())
def delete_me(request):
    user = request.user
    HostToken.objects.filter(user=user).delete()
    user.is_active = False
    user.save(update_fields=["is_active"])
    return {"ok": True}


@auth_router.patch("/me", response=UserOut, auth=HostTokenAuth())
def update_me(request, payload: UserUpdateIn):
    user = request.user
    data = payload.model_dump(exclude_unset=True)

    new_username = data.get("username")
    if new_username and new_username != user.username:
        if User.objects.filter(username=new_username).exists():
            raise HttpError(409, "Username already taken")

    for field, value in data.items():
        setattr(user, field, value)
    user.save()
    return UserOut.from_orm(user)


@auth_router.post("/change-password", response=OkOut, auth=HostTokenAuth())
def change_password(request, payload: ChangePasswordIn):
    user = request.user
    if not user.check_password(payload.current_password):
        raise HttpError(401, "Current password is incorrect")

    candidate = User(username=user.username, display_name=user.display_name)
    try:
        validate_password(payload.new_password, user=candidate)
    except ValidationError as exc:
        raise HttpError(422, "; ".join(exc.messages))

    user.set_password(payload.new_password)
    user.save(update_fields=["password"])
    return {"ok": True}
