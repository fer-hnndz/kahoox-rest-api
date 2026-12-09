"""
URL configuration for backend project.
"""

from django.conf import settings
from django.contrib import admin
from django.urls import path, re_path
from django.views.static import serve

from api import api

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/", api.urls),
]

# Local media serving works in both DEBUG and production. For high traffic,
# put Nginx or object storage in front and remove this route.
if settings.MEDIA_URL.startswith("/"):
    media_prefix = settings.MEDIA_URL.lstrip("/")
    urlpatterns.insert(
        0,
        re_path(
            rf"^{media_prefix}(?P<path>.*)$",
            serve,
            {"document_root": settings.MEDIA_ROOT},
        ),
    )
