# ADR-0001: eenvoudige stapel in plaats van de volledige stapel uit het plan

Status: aangenomen (2026-11-26)

## Context

CLAUDE_PLAN.md §23 noemt PostgreSQL, Redis, Celery, Qdrant/Meilisearch en een Next.js/shadcn-frontend, verdeeld
over meerdere containers. De platformstandaard (contract 1.3) vraagt juist één image, `/appdata` en minimale
rechten. Het plan zegt zelf: "Prefer a working local MVP over optional features" (§35.13).

## Besluit

| Plan | Gekozen | Waarom |
|------|---------|--------|
| PostgreSQL | SQLite (WAL); PostgreSQL via `DATABASE_URL` mogelijk | één container, geen wachtwoorden, back-up = snapshot |
| Redis + Celery | planner-thread in de dienst, FFmpeg als subprocessen | minder onderdelen; de taken zijn I/O-gebonden |
| Qdrant/Meilisearch | SQLite FTS5 (diakriet-ongevoelig) | lokaal zoeken op titel, show, datum, onderwerp en transcript zonder extra dienst |
| Next.js + shadcn | statische UI zonder build (HTML/JS/CSS in het pakket) | geen Node in het image, geen CDN, werkt offline |
| Alembic-migraties | `create_all` bij de start | schema 0.1.0; Alembic zodra het schema verandert |
| versleutelde geheimen | `/appdata/config/secrets.yaml` (0600) + verwijzingen `${NAAM}` | geen sleutelbeheer nodig; waarden nooit in database of logboek |
| Idempotency-Key-opslag | natuurlijke sleutels (`dedupe_key`, unieke zender+URL, naam) | herhaalde verzoeken maken geen duplicaten |
| hls.js-speler in de UI | directe links naar HLS/media | geen externe scripts; Jellyfin en mediaspelers spelen af |
| native Jellyfin-plugin | M3U + XMLTV + bibliotheekmap (plan §35.14: bestandsbrug eerst) | werkt met elke Jellyfin |

## Gevolgen

- De poortkeuze 30470 is een voorstel; die moet nog in de poortlijst van het platformcontract.
- De Hub-inschrijving en events (contract §3, §8) zijn beschreven in [integration.md](../integration.md) maar niet
  gebouwd: de app werkt los, zoals de opdracht vraagt.
- Meer gelijktijdige opnames dan één NAS aankan, wordt begrensd door `max_concurrent_recordings`.
