# API (overzicht)

Volledige specificatie: `GET /api/openapi.json` (interactief op `/api/docs`).

**Authenticatie:** `Authorization: Bearer <token>`.
- Rollen: `viewer` < `recorder` < `admin`.
- Het beheertoken staat in `/appdata/config/admin_token`. Extra tokens maak je met `POST /api/v1/tokens`; ze worden
  alleen gehasht opgeslagen.
- Alleen M3U, XMLTV, `/live/*` en `/ws/events` accepteren `?token=`, omdat spelers geen headers sturen.
- Media-links zijn ondertekend (`?sig=`, 1 uur geldig).

**Fouten:** `{"code", "message", "details", "trace_id"}`. JSON-bodies mogen maximaal 1 MiB zijn; uploads hebben een
eigen grens.

| Gebied | Eindpunten |
|--------|-----------|
| Zenders | `GET/POST /api/v1/channels`, `GET/PUT/DELETE /api/v1/channels/{id}`, `GET …/{id}/epg`, `GET …/{id}/sources`, `POST …/{id}/record`, `GET …/{id}/recordings` |
| Gewenste zenders | `GET/POST /api/v1/desired-channels`, `POST …/resolve` (alleen tonen), `PUT/DELETE …/{id}` (keuze bij dubbelzinnig) |
| Bronzoeken | `POST /api/v1/channels/{id}/discover-live` (`dry_run` mogelijk), `GET …/live-candidates`, `POST …/select-source` (vastpinnen) |
| Providers | `GET/POST /api/v1/live-source-providers`, `PUT/DELETE …/{id}`, `POST …/{id}/test` |
| Bronnen | `GET/POST /api/v1/sources`, `GET/PUT/DELETE …/{id}`, `POST …/{id}/test`, `POST …/{id}/health-check` |
| Plannen | `GET/PUT /api/v1/channels/{id}/plan`, `POST …/plan/refresh`, `POST /api/v1/plans/dry-run?days=` |
| Opnames | `GET/POST /api/v1/recordings`, `GET …/{id}`, `POST …/{id}/pause|resume|stop`, `DELETE …/{id}` (annuleren) |
| Import | `POST /api/v1/import/nzb`, `POST …/torrent` (bestand of `magnet`), `POST …/file`, `GET …/jobs`, `GET …/jobs/{id}` |
| Media | `GET /api/v1/media`, `GET/DELETE …/{id}`, `GET/PUT …/{id}/transcript`, `POST …/{id}/state` (gekeken/bewaren), `GET /media/{id}/stream?sig=`, `GET /media/{id}/thumbnail?sig=` |
| Zoeken | `GET /api/v1/search?q=&channel_id=&show=&date_from=&date_to=` |
| EPG | `POST /api/v1/epg/import` (XMLTV-upload), `POST /api/v1/epg/refresh` |
| Auto-start | `POST /api/v1/auto/start` (zie onder), `GET /api/v1/auto/status`, `POST /api/v1/auto/refresh` |
| Opruimen | `POST /api/v1/retention/run?dry_run=true` |
| Jellyfin / Jelly Leon | `GET /api/v1/jellyfin/live.m3u`, `GET …/xmltv.xml`, `GET …/channels`, `GET …/epg`, `GET …/live-playlists`, `GET …/status`, `POST …/publish` |
| Live | `GET /live/{zender}/index.m3u8`, `GET /live/{zender}/seg-N.ts` |
| Thuis | `POST /api/v1/home/commands/start-recording`, `POST …/stop-recording`, `GET /api/v1/home/state` |
| Platform | `GET /healthz`, `GET /readyz`, `GET /metrics`, `GET /connector/v1/health`, `GET /connector/v1/discover`, WebSocket `/ws/events?token=` |
| Beheer | `POST/GET /api/v1/tokens`, `DELETE …/{id}`, `GET /api/v1/me`, `GET /api/v1/audit` |

## Auto-start

```json
POST /api/v1/auto/start
{
  "text": "NPO 1, RTL 4 en alle nieuwszenders. Neem alles op en zet het in Jellyfin",
  "quality_profile": "original",
  "retention_days": 7,
  "dry_run": false
}
```

Het antwoord bevat:
- `resolved_channels`, `ambiguous` (met keuzes) en `unknown`.
- `source_resolution`: per zender de beste kandidaat met scoreverklaring en het aantal terugvalbronnen.
- `jobs`: aangemaakt, bijgewerkt en geannuleerd.
- `recordings_started`.

Met `dry_run: true` komt er `plan_preview` bij: het aantal opnames en de geschatte opslag per zender. Er wordt dan
niets opgeslagen.
