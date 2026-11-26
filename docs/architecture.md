# Architectuur

Leon TV Source Architect is één Python-dienst (FastAPI) met een ingebouwde planner, FFmpeg als
mediamotor en SQLite (WAL) als opslag. De app draait als één container met `/appdata` als enige
schrijfbare plek. Afwijkingen van CLAUDE_PLAN.md staan in [ADR-0001](adr/0001-eenvoudige-stapel.md).

```
           UI (/)  ·  REST /api/v1  ·  /live/*.m3u8  ·  M3U/XMLTV  ·  /metrics  ·  WebSocket /ws/events
                                         │
  ┌────────────── Engine (orchestrator.py, achtergrondthread, elke 15 s) ───────────────┐
  │ desired channels ─► discovery ─► bindings ─► planner ─► recorder ─► media/library   │
  │ (channels.py)      (providers,   (primair +  (sync_jobs, (FFmpeg-     (NFO, beelden, │
  │                     probe,        fallbacks)  dedupe)     segmenten,   zoekindex)    │
  │                     scoring)                              failover)                  │
  │ epg.py (XMLTV) ─────────────────────────────┘             importer.py (SAB/qBit/     │
  │ retention.py (budget, bewaartermijn)                       lokaal) ─┘                │
  │ live.py (HLS-restream op aanvraag)                                                   │
  └──────────────────────────────────────────────────────────────────────────────────────┘
                                         │
                 /appdata: config/ (db, settings, secrets, token), media/, cache/, downloads/, logs/
```

## Modules

| Module | Rol |
|--------|-----|
| `channels.py` + `data/channels_nl.json` | Nederlands zenderregister (alleen feiten, geen bronnen), aliassen, resolver voor lijst en vrije tekst (groepen, intenties, dubbelzinnig, onbekend). |
| `orchestrator.py` | Opstartvolgorde, auto-start, proefrun, periodieke taken. Verzoeken worden opgeslagen; na een herstart gaat alles verder. |
| `providers.py` | Generieke connectors: M3U (pad/URL), HDHomeRun lineup, SAT>IP, Enigma2, zoek-API (JSON), lokaal register, capture. Bronnen komen alleen uit gebruikersconfiguratie. |
| `probe.py` | FFprobe + korte leestest met tijdslimiet, gelijktijdigheidsgrens, protocol-whitelist, `nice` en geen core dumps. |
| `discovery.py` | Kandidaten per zender, gewogen en uitlegbare score, primair + terugval, verval en pensioen van bronnen. |
| `epg.py` + `xmltv.py` | XMLTV-import (defusedxml, grootte-limiet), zenderkoppeling, shows, verdwenen programma's opruimen. |
| `planner.py` | Plannen per zender (`record_all`, `record_current`, `record_epg_categories`, `record_time_windows`, `record_manual_only`, `never`). Jobs met vaste `dedupe_key`, dus geen dubbele opnames. Zomertijd via zoneinfo. |
| `recorder.py` | Opname in segmenten per bron; bij uitval naar de volgende bron; pauze, hervatten, stoppen; herstel na herstart; gaten en `complete`/`partial`. |
| `media.py` + `library.py` | Plaatsing in Jellyfin-indeling (`Show/Season YYYY/Show - YYYY-MM-DD HHMM - Titel.ext`), NFO, thumb, poster/fanart, zoekindex. |
| `importer.py` + `downloaders.py` | NZB naar SABnzbd, torrent/magnet naar qBittorrent (eigen categorie), lokale bestanden; scan, EPG-match, zelfde publicatiestap. |
| `search.py` + `ai.py` | FTS5 op titel, show, beschrijving, onderwerpen en transcript. Transcript uit ondertitelbestand, upload of optionele lokale STT. |
| `live.py` | HLS-restream (copy) op aanvraag, opruimen na 60 s zonder kijkers, terugval naar een andere bron. |
| `retention.py` | Bewaartermijn per plan, terugkijkvenster, gekeken-verlenging, `keep`, globaal opslagbudget. Alleen in de opnamebibliotheek. |
| `security.py`, `netpolicy.py` | Tokens met rollen, ondertekende media-URL's, redactie in logboeken; URL- en padbeleid, redirects per stap opnieuw gecontroleerd, groottegrenzen. |

## Twee routes, één publicatiestap

- **Live:** provider → kandidaat → probe → binding → recorder (FFmpeg `-c copy`) → `publish_media`.
- **Bestand:** NZB/torrent/lokaal → downloadclient → `importer.scan_job` → `publish_media` (hardlink of kopie;
  het origineel blijft van de downloadclient).

## Proefrun

`POST /api/v1/auto/start` met `dry_run: true` (en `POST /api/v1/plans/dry-run`) lost zenders op zonder ze op te
slaan. De probes draaien wel (dat is meten, geen actie), maar kandidaten, bronnen, plannen en jobs worden niet
geschreven. Er wordt niets opgenomen, gedownload, gepubliceerd of verwijderd. Alleen `last_checked_at` en de
gezondheid van providers worden bijgewerkt. `POST /api/v1/retention/run` staat standaard op `dry_run=true`.

## Gebeurtenissen en metingen

`events.emit` schrijft naar het logboek, de WebSocket `/ws/events` en de lijst `recent` (te zien in
`/api/v1/auto/status`). `/metrics` geeft Prometheus-tellers en -meters (`leon_tv_*`).
