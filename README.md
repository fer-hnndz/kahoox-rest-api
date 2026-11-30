# Kahoot backend

Django 6.1 + Django Ninja API.

## Levantar

```bash
uv run python manage.py migrate
uv run python manage.py runserver
```

## API

- Docs (Scalar): `http://127.0.0.1:8000/api/docs`
- OpenAPI JSON: `http://127.0.0.1:8000/api/openapi.json`

## Auth de hosts

Los endpoints `/api/host/...` usan la sesión de Django. Desde un browser:

1. `GET /api/auth/csrf` → devuelve `csrfToken` y setea la cookie `csrftoken`.
2. `POST /api/auth/login` (o `/register`) con header `X-CSRFToken`.
3. Enviar `X-CSRFToken` en todo POST/PATCH de `/api/host/...`.
4. `GET /api/auth/me` y `POST /api/auth/logout`.

Si el front corre en otro origen, configurar `CORS_ALLOWED_ORIGINS` y `CSRF_TRUSTED_ORIGINS` (ver `.env.example`). Nunca usar `*` con credenciales.

## Tests

```bash
uv run python manage.py test
```
