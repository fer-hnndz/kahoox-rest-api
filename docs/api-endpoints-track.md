# Kahoox REST API — Track de endpoints

Actualizado: 2026-12-07

**Leyenda**

- `P0` bloquea una pantalla que ya existe.
- `P1` completa el flujo.
- `P2` mejora/opcional.
- `[x]` implementado.
- `[ ]` pendiente.
- **Parcial** = hay una base funcionando, pero falta el comportamiento completo.

**Estado general**

- Docentes: registro/login con bearer token (`HostToken`, SHA-256, TTL configurable).
- Estudiantes: guests con token por partida; no se registran.
- Historial, estadísticas, CRUD y paginación: implementados contra la DB.
- Estado vivo de una partida: implementado en `GameStateStore` (dict en memoria), no en el modelo `Game`.
- Realtime: implementado con Django Channels + WebSockets y `InMemoryChannelLayer` (un solo proceso).

**Commits de esta etapa**

| Commit | Contenido |
|---|---|
| `5e0a68b` | Auth de docentes con bearer tokens |
| `ee0d93c` | Edición de perfil y cambio de contraseña |
| `a9ff91d` | CRUD completo del editor de quizzes |
| `3533b0e` | Historial y estadísticas de partidas |
| `8a52f59` | Info pública, resultados y perfil del guest |
| `d9996b6` | Paginación, búsqueda y quizzes públicos |
| `1f1d3af` | Estado vivo, controles del host y WebSockets |

---

## 1. Auth y cuenta

- [x] **`GET /api/auth/me`** — usuario actual.
- [x] **1. `PATCH /api/auth/me`** — editar `username` y `display_name`. **P0**
- [x] **2. `POST /api/auth/change-password`** — cambiar contraseña con la actual. **P0**
- [ ] **3. `POST /api/auth/forgot-password`** — enviar reset. **P1**
- [ ] **4. `POST /api/auth/reset-password`** — completar reset con token. **P1**
- [x] **5. `POST /api/auth/refresh`** — rota el token y revoca el anterior. **P2**
- [x] **6. `DELETE /api/auth/me`** — desactiva la cuenta y revoca todos los tokens (soft delete). **P2**

> `DELETE /api/auth/me` no borra físicamente por `PROTECT` en `QuestionSet.author` y `Game.host`; deja `is_active=False`.

---

## 2. Question sets y preguntas

- [x] **7. `DELETE /api/host/question-sets/{set_id}`** — 409 si el set tiene partidas. **P0**
- [x] **8. `PATCH /api/host/question-sets/{set_id}/questions/{question_id}`** — reemplaza opciones en transacción. **P0**
- [x] **9. `DELETE /api/host/question-sets/{set_id}/questions/{question_id}`** — reindexa; las respuestas pasadas se conservan. **P0**
- [x] **10. `PUT /api/host/question-sets/{set_id}/questions/order`** — reordena y valida IDs. **P0**
- [x] **11. `POST /api/host/question-sets/{set_id}/duplicate`** — duplica set y preguntas. **P1**
- [x] **12. `POST /api/host/question-sets/{set_id}/questions/{question_id}/duplicate`** — duplica pregunta. **P1**
- [x] **13. `PUT /api/host/question-sets/{set_id}/questions`** — reemplazo masivo atómico. **P1**
- [x] **14. `POST/DELETE /api/host/question-sets/{set_id}/questions/{question_id}/image`** — subida multipart (campo `image`), PNG/JPG/GIF/WEBP detectado por contenido, máx. 5 MB (413/415). `image_url` en `QuestionOut` y en el detalle público. Los bytes se guardan en la base de datos (`StoredImage`, `bytea` en Postgres) y se sirven en `GET /api/public/images/{key}` (clave aleatoria que cambia con cada subida, caché `immutable`). La migración 0007 pasó a la base las imágenes subidas antes como archivo. **P2**
- [x] **15. `POST /api/host/question-sets/{set_id}/publish` + `unpublish`** — azúcar sobre `visibility`. **P2**
- [ ] **16. `GET /api/host/question-sets/{set_id}/stats`** — dashboard de uso/precisión. **P2**

- [x] **Materia y descripción** — `subject` (≤80) y `description` (≤500), opcionales, en create/PATCH/detalle/listado/duplicar.

**Reglas actuales**

- 2 a 6 opciones por pregunta.
- Al menos una correcta.
- `SINGLE_CHOICE` y `TRUE_OR_FALSE` exigen exactamente una correcta.
- Las preguntas se pueden editar, reordenar y borrar aunque el set ya se haya jugado. Al editar, las opciones se actualizan por posición (las respuestas pasadas conservan su enlace); al borrar, las respuestas quedan con `question = NULL` y los puntajes no cambian.

---

## 3. Partidas — lado docente

- [x] **17. `GET /api/host/games`** — filtros `status`, `set_id`, paginación; cada fila trae `accuracy` (aciertos/respuestas). **P0**
- [x] **18. `GET /api/host/games/{game_code}`** — estado vivo del host (`phase`, `current_question`, `deadline`, leaderboard). **P0**
- [x] **19. `GET /api/host/games/{game_code}/participants`** — ranking, score, streak, answered_count, accuracy, `connected`, `previous_rank`. **P0**
- [x] **20. `POST /api/host/games/{game_code}/next`** — abre la siguiente pregunta; auto-cierra por deadline. **P0**
- [x] **21. `POST /api/host/games/{game_code}/questions/{question_id}/open`** — abre una pregunta puntual. **P1**
- [x] **22. `POST /api/host/games/{game_code}/questions/{question_id}/close`** — cierra la ventana. **P0**
- [x] **23. `POST /api/host/games/{game_code}/questions/{question_id}/reveal`** — revela correctas y leaderboard. **P1**
- [x] **24. `GET /api/host/games/{game_code}/questions/{question_id}/results`** — conteos, accuracy, tiempo promedio. **P0**
- [x] **25. `GET /api/host/games/{game_code}/leaderboard`** — paginado, con rank/accuracy, `previous_rank` y `connected`. **P0**
- [x] **26. `GET /api/host/games/{game_code}/results`** — resumen final + stats por pregunta. **P0**
- [x] **27. `POST /api/host/games/{game_code}/close`** — cierra lobby o aborta partida. **P1**
- [ ] **28. `POST /api/host/games/{game_code}/restart`** — reiniciar. **P2 — diferido**
- [x] **29. `DELETE /api/host/games/{game_code}`** — borra partida. **P2**
- [ ] **30. `POST /api/host/games/{game_code}/participants/{participant_id}/kick`** — expulsar. **P2 — diferido**
- [x] **31. `GET /api/host/games/{game_code}/export.csv`** — ranking en CSV. **P2**
- [ ] **32. `PATCH /api/host/games/{game_code}`** — pausar/reanudar. **P2 — diferido**

**Flujo vivo:** `start` abre la pregunta 0; `next/open` avanzan, `close` cierra la ventana, `reveal` muestra correctas y `finish/close` terminan. Todo emite eventos por WebSocket.

---

## 4. Partidas — lado invitado/estudiante

- [x] **33. `GET /api/guest/games/{game_code}`** — info pública: título, status, question_count, can_join. **P1**
- [x] **34. `GET /api/guest/games/{game_code}/questions/current`** — pregunta actual sin correctas, con deadline. **P0**
- [x] **35. `GET /api/guest/games/{game_code}/questions/{question_id}`** — pregunta puntual para reconexión; solo la abierta o cualquiera si terminó. **P1**
- [x] **36. `GET /api/guest/games/{game_code}/state`** — `phase`, índice, deadline, `server_time`, `remaining_ms`, `revealed`, `is_answered_current`, `can_answer`, rank y participant_count. **P0**
- [x] **37. `GET /api/guest/games/{game_code}/answers/{question_id}`** — resultado propio; `correct_option_ids` si el estado ya reveló o la partida terminó. **P0**
- [x] **38. `GET /api/guest/games/{game_code}/summary`** — resumen final personal. **P1**
- [x] **39. `GET /api/guest/games/{game_code}/me`** — perfil del participante. **P1**
- [x] **40. `POST /api/guest/games/{game_code}/leave`** — en lobby borra; en running con respuestas marca `abandoned_at` y emite `participant_left`. **P2**
- [x] **41. `GET /api/guest/games/{game_code}/participants`** — lista con rank/score. **P2**
- [ ] **42. `POST /api/guest/games/{game_code}/reconnect`** — azúcar; el token ya permite reconectar. **P2**

**Cambios de comportamiento**

- [x] `POST /join`: devuelve `game_title`, `question_count`, `status`; nickname único por partida → 409.
- [x] `POST /join` acepta `avatar_color` (`#rrggbb`, default `#46178f`); se devuelve en join, `me`, `summary`, participantes y leaderboards.
- [x] `POST /answers`: valida que sea la pregunta abierta y usa `question_started_at`/`deadline` del estado vivo.
- [x] Leaderboards: `rank`, `accuracy`, `answered_count`.
- [x] `GET /state`: `current_index` sale del estado del juego, no de las respuestas del participante.
- [x] `previous_rank`: snapshot antes de abrir la siguiente pregunta.
- [x] Nickname único por partida con constraint DB case-insensitive.
- [x] `server_time`/`remaining_ms` en state, host state y snapshots/eventos.
- [x] `question_stats` al host en cada respuesta y al cerrar/revelar.
- [x] Auto-cierre por deadline aunque el host esté desconectado.

---

## 5. Tiempo real

- [x] **43. `WS /ws/host/games/{game_code}/`** — eventos de host; auth por primer mensaje. **P0**
- [x] **44. `WS /ws/guest/games/{game_code}/`** — eventos de guest; auth por primer mensaje. **P0**
- [ ] **45. SSE host** — alternativa a WebSocket. **P2**
- [ ] **46. SSE guest** — alternativa a WebSocket. **P2**

> Implementado con Django Channels + `InMemoryChannelLayer` y `daphne`. Es **un solo proceso**; para múltiples workers hace falta `channels_redis` y un store compartido. Ver [`docs/websocket-api.md`](websocket-api.md).

---

## 6. Descubrimiento, búsqueda y paginación

- [x] **47. `GET /api/host/question-sets/discover`** — `q`, `page`, `page_size`, `sort`, `author`. **P2**
- [x] **48. `GET /api/public/question-sets/{set_id}`** — detalle público sin `is_correct`. **P2**
- [x] **49. Paginación** — question sets, games y leaderboards. **P1**
- [x] **50. `GET /api/host/games?status=finished`** — cubierto por #17. **P0**

---

## Fuera de scope / pendiente

1. **Persistencia del estado vivo en DB**: descartada por decisión de producto; el estado RT sigue en memoria.
2. **Redis + store compartido**: fuera de scope; no escalar a múltiples workers/containers.
3. **Forgot/reset password**: ignorado.
4. #14 `is_correct` diferido hasta reveal: se mantiene el comportamiento actual para no romper el cliente.
5. #16 stats de set, #28 restart, #30 kick, #32 pausa.
6. #42 `POST /reconnect` (la reconexión ya funciona con token + snapshot).
7. #45/#46 SSE (alternativa a WebSocket).
8. Imágenes: viven en la base de datos; no hace falta volumen de media ni bucket.

## Decisiones tomadas

- `DELETE /api/auth/me` desactiva (`is_active=False`) y revoca tokens; no borra por los `PROTECT`.
- Nickname único por partida con constraint DB case-insensitive.
- `previous_rank` se guarda en el estado en memoria antes de abrir la siguiente pregunta.
- `server_time` y `remaining_ms` se calculan server-side; el front solo aplica offset.
- `close` marca `cancelled_at`; `finish` marca `finished_at` sin cancelación.
- La presencia usa `last_seen_at` con ventana de `GUEST_INACTIVE_SECONDS` (20 s por defecto, dos pings perdidos); `abandoned_at` conserva respuestas. Un jugador inactivo no impide el cierre anticipado de la pregunta.
- El auto-cierre corre en un hilo del proceso ASGI (single-process).
