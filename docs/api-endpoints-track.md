# Kahoox REST API — Track de endpoints

Actualizado: 2026-12-05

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
- Estado vivo de una partida: **pendiente**; irá en un dict/cache, no en el modelo `Game`.
- Realtime (WS/SSE): **pendiente**.

**Commits de esta etapa**

| Commit | Contenido |
|---|---|
| `5e0a68b` | Auth de docentes con bearer tokens |
| `ee0d93c` | Edición de perfil y cambio de contraseña |
| `a9ff91d` | CRUD completo del editor de quizzes |
| `3533b0e` | Historial y estadísticas de partidas |
| `8a52f59` | Info pública, resultados y perfil del guest |
| `d9996b6` | Paginación, búsqueda y quizzes públicos |

---

## 1. Auth y cuenta

- [x] **`GET /api/auth/me`** — usuario actual.
- [x] **1. `PATCH /api/auth/me`** — editar `username` y `display_name`. **P0**
- [x] **2. `POST /api/auth/change-password`** — cambiar contraseña con la actual. **P0**
- [ ] **3. `POST /api/auth/forgot-password`** — enviar reset. **P1**
- [ ] **4. `POST /api/auth/reset-password`** — completar reset con token. **P1**
- [ ] **5. `POST /api/auth/refresh`** — renovar token antes de expirar. **P2**
- [ ] **6. `DELETE /api/auth/me`** — eliminar/desactivar cuenta. **P2**

> Pendiente definir si `DELETE /api/auth/me` desactiva o borra. `QuestionSet.author` y `Game.host` son `PROTECT`.

---

## 2. Question sets y preguntas

- [x] **7. `DELETE /api/host/question-sets/{set_id}`** — 409 si el set tiene partidas. **P0**
- [x] **8. `PATCH /api/host/question-sets/{set_id}/questions/{question_id}`** — reemplaza opciones en transacción. **P0**
- [x] **9. `DELETE /api/host/question-sets/{set_id}/questions/{question_id}`** — reindexa; las respuestas pasadas se conservan. **P0**
- [x] **10. `PUT /api/host/question-sets/{set_id}/questions/order`** — reordena y valida IDs. **P0**
- [x] **11. `POST /api/host/question-sets/{set_id}/duplicate`** — duplica set y preguntas. **P1**
- [x] **12. `POST /api/host/question-sets/{set_id}/questions/{question_id}/duplicate`** — duplica pregunta. **P1**
- [x] **13. `PUT /api/host/question-sets/{set_id}/questions`** — reemplazo masivo atómico. **P1**
- [x] **14. `POST/DELETE /api/host/question-sets/{set_id}/questions/{question_id}/image`** — subida multipart (campo `image`), PNG/JPG/GIF/WEBP detectado por contenido, máx. 5 MB (413/415). `image_url` en `QuestionOut` y en el detalle público. Storage local en `MEDIA_ROOT`, servido en `/api/media/` solo con `DEBUG`. **P2**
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
- [ ] **18. `GET /api/host/games/{game_code}`** — estado vivo del host (`phase`, `current_question`, `deadline`). **P0 — diferido al store de estado**
- [x] **19. `GET /api/host/games/{game_code}/participants`** — ranking, score, streak, answered_count, accuracy. **P0**
- [ ] **20. `POST /api/host/games/{game_code}/next`** — abrir siguiente pregunta. **P0 — diferido**
- [ ] **21. `POST /api/host/games/{game_code}/questions/{question_id}/open`** — abrir pregunta puntual. **P1 — diferido**
- [ ] **22. `POST /api/host/games/{game_code}/questions/{question_id}/close`** — cerrar ventana. **P0 — diferido**
- [ ] **23. `POST /api/host/games/{game_code}/questions/{question_id}/reveal`** — revelar correcta. **P1 — diferido**
- [x] **24. `GET /api/host/games/{game_code}/questions/{question_id}/results`** — conteos, accuracy, tiempo promedio. **P0**
- [x] **25. `GET /api/host/games/{game_code}/leaderboard`** — paginado, con rank/accuracy. **P0**
- [x] **26. `GET /api/host/games/{game_code}/results`** — resumen final + stats por pregunta. **P0**
- [x] **27. `POST /api/host/games/{game_code}/close`** — cierra lobby o aborta partida. **P1**
- [ ] **28. `POST /api/host/games/{game_code}/restart`** — reiniciar. **P2 — diferido**
- [x] **29. `DELETE /api/host/games/{game_code}`** — borra partida. **P2**
- [ ] **30. `POST /api/host/games/{game_code}/participants/{participant_id}/kick`** — expulsar. **P2 — diferido**
- [x] **31. `GET /api/host/games/{game_code}/export.csv`** — ranking en CSV. **P2**
- [ ] **32. `PATCH /api/host/games/{game_code}`** — pausar/reanudar. **P2 — diferido**

**Existe base:** crear partida, `start`, `finish`. El avance/cierre/reveal por pregunta sigue pendiente.

---

## 4. Partidas — lado invitado/estudiante

- [x] **33. `GET /api/guest/games/{game_code}`** — info pública: título, status, question_count, can_join. **P1**
- [ ] **34. `GET /api/guest/games/{game_code}/questions/current`** — pregunta actual con deadline. **P0 — diferido**
- [ ] **35. `GET /api/guest/games/{game_code}/questions/{question_id}`** — pregunta puntual. **P1 — diferido**
- [ ] **36. `GET /api/guest/games/{game_code}/state`** — **parcial**: agregados `rank` y `participant_count`; falta `phase`/`deadline` y `current_index` controlado por el servidor. **P0**
- [x] **37. `GET /api/guest/games/{game_code}/answers/{question_id}`** — resultado propio; `correct_option_ids` solo si la partida terminó. **P0**
- [x] **38. `GET /api/guest/games/{game_code}/summary`** — resumen final personal. **P1**
- [x] **39. `GET /api/guest/games/{game_code}/me`** — perfil del participante. **P1**
- [x] **40. `POST /api/guest/games/{game_code}/leave`** — solo en lobby. **P2**
- [x] **41. `GET /api/guest/games/{game_code}/participants`** — lista con rank/score. **P2**
- [ ] **42. `POST /api/guest/games/{game_code}/reconnect`** — azúcar; el token ya permite reconectar. **P2**

**Cambios de comportamiento**

- [x] `POST /join`: devuelve `game_title`, `question_count`, `status`; nickname único por partida → 409.
- [x] `POST /join` acepta `avatar_color` (`#rrggbb`, default `#46178f`); se devuelve en join, `me`, `summary`, participantes y leaderboards.
- [ ] `POST /answers`: validar que sea la pregunta abierta y usar `question_started_at` del estado vivo; hoy usa el horario calculado.
- [x] Leaderboards: `rank`, `accuracy`, `answered_count`.
- [ ] `GET /state`: dejar de derivar `current_index` de las respuestas del participante; usar el índice del juego.
- [ ] `previous_rank`: falta snapshot.

---

## 5. Tiempo real (diferido)

- [ ] **43. `WS /api/ws/host/games/{game_code}`** — eventos de host. **P0 para vivo**
- [ ] **44. `WS /api/ws/guest/games/{game_code}`** — eventos de guest. **P0 para vivo**
- [ ] **45. `GET /api/host/games/{game_code}/events` (SSE)** — alternativa a WS. **P2**
- [ ] **46. `GET /api/guest/games/{game_code}/events` (SSE)** — alternativa a WS. **P2**

> Requiere Django Channels o SSE. Mientras tanto, polling contra `GET /state` y `GET /host/games/{code}/participants`.

---

## 6. Descubrimiento, búsqueda y paginación

- [x] **47. `GET /api/host/question-sets/discover`** — `q`, `page`, `page_size`, `sort`, `author`. **P2**
- [x] **48. `GET /api/public/question-sets/{set_id}`** — detalle público sin `is_correct`. **P2**
- [x] **49. Paginación** — question sets, games y leaderboards. **P1**
- [x] **50. `GET /api/host/games?status=finished`** — cubierto por #17. **P0**

---

## Pendiente inmediato (sin realtime)

1. **Estado vivo en dict/cache**: `phase`, `current_index`, `question_started_at`, `deadline`.
2. Endpoints #20–#23 (`next`, `open`, `close`, `reveal`) sobre ese store.
3. #18 detalle de partida del host y #34–#36 pregunta/estado del guest.
4. #42 reconnect (opcional; el token ya alcanza).
5. #3/#4 forgot/reset password.
6. #16 stats de set, #28 restart, #30 kick, #32 pausa.
7. #43–#46 WebSocket/SSE.

## Decisiones pendientes

- `DELETE /api/auth/me`: desactivar vs borrar.
- Nickname único: hoy chequeo en aplicación; evaluar constraint DB `(game, nickname)`.
- `previous_rank`: snapshot en el store o calcular solo rank actual.
- Imágenes: hoy storage local; en producción falta servir `MEDIA_ROOT` (o pasar a S3).
- Realtime: Channels vs SSE vs polling.
