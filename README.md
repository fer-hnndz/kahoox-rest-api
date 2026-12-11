# Kahoot backend

Django 6.1 + Django Ninja API.

## Levantar

```bash
uv run python manage.py migrate
uv run python manage.py runserver
```

## Base de datos

- Sin `DATABASE_URL`, usa SQLite local (`proyecto_kahoot/db.sqlite3`).
- Con `DATABASE_URL`, usa Postgres:
  ```bash
  DATABASE_URL=postgresql://usuario:password@host:5432/kahoox \
    uv run python manage.py migrate
  ```
- En `DJANGO_ENV=prod`, `DATABASE_URL` es obligatorio.

## API

- Docs (Scalar): `http://127.0.0.1:8000/api/docs`
- OpenAPI JSON: `http://127.0.0.1:8000/api/openapi.json`
- Track de endpoints: [`docs/api-endpoints-track.md`](docs/api-endpoints-track.md)
- WebSocket API: [`docs/websocket-api.md`](docs/websocket-api.md)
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

## Juego en vivo (WebSocket)

- Host: `ws://127.0.0.1:8000/ws/host/games/{code}/`
- Guest: `ws://127.0.0.1:8000/ws/guest/games/{code}/`
- Auth: primer mensaje `{"type":"auth","token":"..."}`.
- Estado y channel layer: **en memoria**, un solo proceso.
- En producción: `daphne -b 0.0.0.0 -p 8000 backend.asgi:application` (o Uvicorn).
- Para múltiples workers: Redis + `channels_redis` y un `GameStateStore` compartido.

El contrato completo está en [`docs/websocket-api.md`](docs/websocket-api.md).

## Entornos y secretos

- **Dev:** crear `proyecto_kahoot/.env` desde `proyecto_kahoot/.env.example`. `settings.py` lo carga solo si `DJANGO_ENV != prod`.
- **Prod:** `DJANGO_ENV=prod`; `settings.py` **no** carga `.env`. Hay que inyectar `SECRET_KEY`, `ALLOWED_HOSTS` y `DATABASE_URL` como environment vars.
- **Compose:** `.env.compose` se usa solo para interpolar variables del compose; no lo lee Django dentro del contenedor.
- Si el `.env` de la raíz está trackeado en git, sacarlo con `git rm --cached .env` y rotar sus secretos.

## Docker + Caddy en el host

El compose levanta **Postgres + API**. Caddy corre en el host y entra por un puerto de loopback configurable.

```bash
cp .env.compose.example .env.compose
# editar .env.compose, sobre todo API_PORT, SECRET_KEY y POSTGRES_PASSWORD

docker compose --env-file .env.compose up -d --build
```

La API se publica solo en:

```text
127.0.0.1:${API_PORT}:8000
```

Caddy del host apunta al mismo puerto:

```bash
sudo cp Caddyfile /etc/caddy/Caddyfile
sudo cp .env.caddy.example /etc/caddy/caddy.env
sudo systemctl edit caddy
```

Agregar al override de systemd:

```ini
[Service]
EnvironmentFile=/etc/caddy/caddy.env
```

```bash
sudo systemctl daemon-reload
sudo systemctl restart caddy
```

- **Local:** `API_PORT=8000` en `.env.compose` y `.env.caddy`; `DOMAIN=:8080` en `.env.caddy` → `http://localhost:8080/api/docs`.
- **Producción:** `DOMAIN=kahoox.example.com`, `API_PORT=8000`, `ALLOWED_HOSTS` y `CORS_ALLOWED_ORIGINS` del dominio real.
- Caddy proxya todo a la API; **WhiteNoise** sirve `/static/`. Las imágenes de las preguntas se guardan en Postgres y se sirven en `/api/public/images/{key}`.
- El volumen de media solo hace falta para que la migración `0007` copie a la base las imágenes subidas antes como archivo; después se puede quitar. `volumes-init` ajusta sus permisos para el usuario no-root `app`.
- Si cambiás `API_PORT`, cambialo en `.env.compose` **y** en `.env.caddy`.

## Tests

```bash
uv run python manage.py test
```
