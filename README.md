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

Rutas:

| Método | Ruta | Auth | Descripción |
|---|---|---|---|
| `POST` | `/api/host/question-sets` | Sesión | Crear quiz |
| `GET` | `/api/host/question-sets` | Sesión | Listar quizzes propios |
| `GET` | `/api/host/question-sets/{id}` | Sesión | Detalle con preguntas |
| `PATCH` | `/api/host/question-sets/{id}` | Sesión | Editar quiz |
| `POST` | `/api/host/question-sets/{id}/questions` | Sesión | Agregar pregunta |
| `POST` | `/api/host/games?set_id={id}` | Sesión | Crear juego |
| `POST` | `/api/host/games/{code}/start` | Sesión | Iniciar juego |
| `POST` | `/api/host/games/{code}/finish` | Sesión | Finalizar juego |
| `POST` | `/api/guest/games/{code}/join` | Público | Unirse; devuelve el bearer token |
| `POST` | `/api/guest/games/{code}/answers` | `Bearer <token>` | Responder |
| `GET` | `/api/guest/games/{code}/state` | `Bearer <token>` | Estado del jugador |
| `GET` | `/api/guest/games/{code}/leaderboard` | `Bearer <token>` | Ranking |

El token de guest se genera en el servidor, se guarda como SHA-256 y solo sirve para el juego al que pertenece. La identidad del participante se deriva del header `Authorization`, nunca del body.

## Tests

```bash
uv run python manage.py test
```
