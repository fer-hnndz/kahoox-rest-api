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
- Track de endpoints: [`docs/api-endpoints-track.md`](docs/api-endpoints-track.md)
- Exportar el schema sin servidor:
  ```bash
  uv run python manage.py export_openapi_schema --api api.api --output openapi.json --indent 2
  ```

## Auth de docentes

Los docentes se registran/loguean y reciben un bearer token:

1. `POST /api/auth/register` o `POST /api/auth/login` → `{token, user}`.
2. Enviar `Authorization: Bearer <token>` en todo `/api/host/...`.
3. `GET /api/auth/me` y `POST /api/auth/logout` (revoca el token actual).

El token expira según `HOST_TOKEN_TTL_DAYS` (default 7). Los estudiantes no se registran: entran como guests con el token que devuelve `/api/guest/games/{code}/join`.

Si el front corre en otro origen, configurar `CORS_ALLOWED_ORIGINS` (ver `.env.example`).

## Tests

```bash
uv run python manage.py test
```
