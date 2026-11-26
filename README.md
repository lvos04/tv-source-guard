# Leon TV Source Architect

Persoonlijke, lokale TrueNAS-app die tv uit **door de gebruiker ingestelde** bronnen vindt, opneemt en archiveert.

- Gewenste zenders als lijst of in gewone taal ("NPO 1, RTL 4 en alle nieuwszenders, neem alles op"). Dubbelzinnige
  namen kies je zelf.
- Zoekt bronnen in je eigen providers (M3U, HDHomeRun, SAT>IP, Enigma2, zoek-API, capture, lokale lijst) en test
  elke kandidaat met FFprobe. Scoort uitlegbaar op match, kwaliteit, stabiliteit, latentie, betrouwbaarheid en
  historie, en houdt per zender een primaire bron met terugvalbronnen.
- Plan per zender (alles, alleen terugkijken, categorieën, tijdvakken, handmatig) uit XMLTV. Programma's die al
  bezig zijn, worden direct opgenomen. Geen dubbele opnames, wisselt bron bij uitval en legt `complete`/`partial` vast.
- Bibliotheek in Jellyfin-indeling met NFO, thumb, poster en fanart. Live-HLS, M3U en XMLTV op het LAN voor
  Jellyfin Live TV; lokale API voor Jelly Leon.
- NZB (SABnzbd), torrent/magnet (qBittorrent) en lokale bestanden gaan door dezelfde metadata- en publicatiestap.
- Lokaal zoeken op titel, show, datum, onderwerp en transcript. AI is optioneel.
- Proefrun, bewaartermijnen, opslagbudget, bronverval, logboek, `/metrics`, `/healthz`, `/readyz`.

**Niet inbegrepen, bewust:** geen meegeleverde IPTV-lijsten, indexers, trackers of scrapingdoelen. Geen DRM- of
betaalmuuromzeiling en geen publieke distributie. Je bent zelf verantwoordelijk voor de bronnen die je instelt.

## Snel starten (ontwikkeling)

```bash
make venv
```

```bash
LEONTV_DATA_DIR=./var .venv/bin/leontv serve --port 30470
```

Open http://127.0.0.1:30470/ en plak het token uit `./var/config/admin_token`.

## Documentatie

- Installatie op TrueNAS: [deploy/truenas/CUSTOM_APP.md](deploy/truenas/CUSTOM_APP.md)
- Architectuur: [docs/architecture.md](docs/architecture.md), keuzes: [docs/adr/](docs/adr/)
- API: [docs/api.md](docs/api.md) (OpenAPI live op `/api/docs`)
- Koppelingen met andere diensten: [docs/integration.md](docs/integration.md)
- Voorbeeldconfiguratie: [data/examples/](data/examples/)
- Het volledige ontwerp: [CLAUDE_PLAN.md](CLAUDE_PLAN.md)

## Tests

```bash
make lint test
```

De E2E-test maakt synthetische live-HLS-streams met FFmpeg op 127.0.0.1. Er worden geen externe bronnen gebruikt.

Licentie: GPL-3.0.
