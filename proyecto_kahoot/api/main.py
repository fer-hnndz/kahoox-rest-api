from ninja import NinjaAPI
from scalar_ninja import ScalarViewer

from .routers.auth import auth_router
from .routers.guest import guest_router
from .routers.host import host_router
from .routers.public import public_router


api = NinjaAPI(
    title="Kahoot API",
    version="1.0.0",
    description="API for building quizzes and running live games.",
    docs=ScalarViewer(),
)

api.add_router("/auth/", auth_router)
api.add_router("/host/", host_router)
api.add_router("/guest/", guest_router)
api.add_router("/public/", public_router)
