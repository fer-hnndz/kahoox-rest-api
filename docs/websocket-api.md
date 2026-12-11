# Kahoox WebSocket API

Contrato para el cliente del juego en vivo.

> Scalar/OpenAPI documenta solo REST. Los WebSockets no aparecen en `/api/docs`. Este documento es la fuente para implementar el cliente (o para generar un AsyncAPI).

## URLs

```text
ws://127.0.0.1:8000/ws/host/games/{game_code}/
ws://127.0.0.1:8000/ws/guest/games/{game_code}/
```

En producción usar `wss://` y el mismo host del backend. `game_code` es numérico de 6 dígitos.

## Autenticación

El browser no permite mandar `Authorization` en el handshake, así que la autenticación va en el **primer mensaje**:

1. El cliente conecta.
2. El servidor manda:
   ```json
   {"event":"auth_required","data":{"timeout_seconds":5}}
   ```
3. El cliente manda:
   ```json
   {"type":"auth","token":"<token>"}
   ```
   - Host: token devuelto por `POST /api/auth/login` o `/register`.
   - Guest: token devuelto por `POST /api/guest/games/{code}/join`.
4. Si es válido, el servidor manda `snapshot` y une al cliente al grupo del juego.
5. Si no autentica en 5 s o el token es inválido, cierra con código `4401`.

El token de guest está scoped a esa partida. Un token de otro juego no sirve.

## Formato de mensajes

Servidor → cliente:

```json
{"event":"<evento>","data":{...}}
```

Cliente → servidor:

```json
{"type":"auth","token":"..."}
{"type":"ping"}
```

El servidor responde `pong` ante `ping`.

## Snapshot inicial

### Host

```json
{
  "event": "snapshot",
  "data": {
    "phase": "question",
    "current_index": 0,
    "current_question_id": 12,
    "question_started_at": "2026-12-07T18:00:00Z",
    "deadline": "2026-12-07T18:00:20Z",
    "revealed": false,
    "question_count": 5,
    "code": "123456",
    "status": 1,
    "question_set_title": "Historia universal",
    "participant_count": 3,
    "leaderboard": [
      {
        "id": 1,
        "nickname": "Ana",
        "avatar_color": "#46178f",
        "score": 150,
        "streak": 1,
        "rank": 1,
        "answered_count": 1,
        "accuracy": 1.0
      }
    ],
    "current_question": {
      "id": 12,
      "idx": 0,
      "text": "¿En qué año...?",
      "question_type": 1,
      "time_limit_seconds": 20,
      "image_url": null,
      "options": [
        {"id": 1, "idx": 0, "label": "1914", "is_correct": true},
        {"id": 2, "idx": 1, "label": "1939", "is_correct": false}
      ]
    }
  }
}
```

### Guest

```json
{
  "event": "snapshot",
  "data": {
    "phase": "question",
    "current_index": 0,
    "current_question_id": 12,
    "question_started_at": "2026-12-07T18:00:00Z",
    "deadline": "2026-12-07T18:00:20Z",
    "revealed": false,
    "question_count": 5,
    "game_title": "Historia universal",
    "participant": {
      "participant_id": 1,
      "nickname": "Ana",
      "avatar_color": "#46178f",
      "score": 150,
      "streak": 1,
      "rank": 1,
      "correct_count": 1,
      "answered_count": 1,
      "accuracy": 1.0
    },
    "question": {
      "id": 12,
      "idx": 0,
      "text": "¿En qué año...?",
      "question_type": 1,
      "time_limit_seconds": 20,
      "image_url": null,
      "index": 0,
      "question_started_at": "2026-12-07T18:00:00Z",
      "deadline": "2026-12-07T18:00:20Z",
      "options": [
        {"id": 1, "idx": 0, "label": "1914"},
        {"id": 2, "idx": 1, "label": "1939"}
      ]
    }
  }
}
```

**El guest nunca recibe `is_correct`.** El host sí.

## Eventos

| Evento | Cuándo | `data` |
|---|---|---|
| `auth_required` | Al conectar | `{timeout_seconds}` |
| `snapshot` | Después de autenticar | Estado completo según rol |
| `participant_joined` | Al hacer join | `{participant:{id,nickname,avatar_color}, participant_count}` |
| `participant_left` | Leave o desconexión > 10 s | `{participant_id, participant_count}` |
| `game_started` | Host inicia | `{state}` |
| `question_opened` | Host abre/avanza | `{state, question}` (host con `is_correct`, guest sin) |
| `question_closed` | Host cierra o vence el deadline | `{state}` |
| `question_stats` | Cada respuesta / cierre / reveal (solo host) | `{question_id, answered_count, participant_count, option_counts}` |
| `question_revealed` | Host revela o auto-cierre | `{state, question_id, correct_option_ids, leaderboard}` |
| `leaderboard_updated` | Al responder / cerrar / revelar | `{leaderboard}` |
| `game_finished` | Host finaliza/cierra | `{state, cancelled_at}` |
| `pong` | Respuesta a ping | `{}` |

`state` tiene:

```json
{
  "phase": "lobby|question|closed|reveal|finished",
  "current_index": 0,
  "current_question_id": 12,
  "question_started_at": "...",
  "deadline": "...",
  "question_closed_at": null,
  "revealed": false,
  "cancelled": false,
  "base_points": 1000,
  "question_count": 5,
  "server_time": "...",
  "remaining_ms": 14320
}
```

`cancelled` es `true` cuando el host cerró la sala (`POST /close`) en vez de finalizarla; también se conoce tras reiniciar el servidor. `base_points` es el máximo de puntos por pregunta.

Todas las filas de leaderboard (eventos y REST) son solo de participantes activos e incluyen `previous_rank` (el puesto antes de la pregunta actual).

El host recibe además `answered_count`, `option_counts`, y cada fila del leaderboard con `connected`. El guest recibe `is_answered_current`, `can_answer` y `revealed` en `GET /state`.

El auto-cierre ocurre en el servidor al vencer `deadline` **o en cuanto todos los participantes conectados respondieron** (también si el último sin responder abandona o lleva más de `GUEST_INACTIVE_SECONDS`, 20 s, sin actividad; hace falta al menos una respuesta): emite `question_closed`, `question_stats` (host), `question_revealed` y `leaderboard_updated`.

### Puntuación

Una respuesta correcta da `round(base_points × (1 − 0.5 × t / T))`, donde `t` es el tiempo del servidor desde que se abrió la pregunta y `T` su límite: 1000 al instante y 500 al vencer el tiempo (con `base_points = 1000`, el valor por defecto). Una incorrecta da 0. La racha se cuenta pero no suma puntos.

## Flujo recomendado del cliente

### Host

1. `POST /api/auth/login` → guardar `token`.
2. `POST /api/host/games?set_id=...` → `game_code`.
3. Abrir WS host y autenticar.
4. `POST /api/host/games/{code}/start` → llega `game_started` + `question_opened`.
5. `POST /api/host/games/{code}/next` → siguiente pregunta.
6. `POST /api/host/games/{code}/questions/{qid}/close` → cerrar respuestas.
7. `POST /api/host/games/{code}/questions/{qid}/reveal` → correctas + leaderboard.
8. `POST /api/host/games/{code}/finish` → `game_finished`.

### Guest

1. `GET /api/guest/games/{code}` → verificar `can_join`.
2. `POST /api/guest/games/{code}/join` → `token`, `participant_id`.
3. Abrir WS guest y autenticar.
4. Renderizar `snapshot.question` o esperar `question_opened`.
5. `POST /api/guest/games/{code}/answers` con el `question_id` actual.
6. Escuchar `question_revealed` para mostrar la correcta.
7. Al terminar, `GET /api/guest/games/{code}/summary`.

### Fallback

Si el WebSocket se cae:

- guest: polling a `GET /api/guest/games/{code}/state` y `/questions/current`.
- host: polling a `GET /api/host/games/{code}`.

Al reconectar, el `snapshot` reconstruye el estado.

## Códigos de cierre

| Código | Significado |
|---|---|
| `1000` | Cierre normal |
| `4401` | Token inválido, expirado, de otro juego o timeout de auth |

## Ejemplo mínimo JS

```js
const ws = new WebSocket(`ws://localhost:8000/ws/guest/games/${code}/`);

ws.onmessage = (event) => {
  const message = JSON.parse(event.data);

  if (message.event === "auth_required") {
    ws.send(JSON.stringify({ type: "auth", token: guestToken }));
    return;
  }

  if (message.event === "snapshot") {
    renderState(message.data);
  }

  if (message.event === "question_opened") {
    renderQuestion(message.data.question, message.data.state.deadline);
  }

  if (message.event === "question_revealed") {
    showCorrectAnswers(message.data.correct_option_ids);
  }
};
```

## Limitaciones actuales

- Estado y channel layer viven **en memoria** y en **un solo proceso**.
- Si el backend reinicia, se pierde la partida en curso; la DB conserva historial y respuestas.
- No hay replay de eventos: al reconectar, usá el `snapshot`.
- Para múltiples workers/containers: `channels_redis` + `GameStateStore` en Redis.
