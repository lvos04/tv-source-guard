# Koppelingen met de andere lvos04-repo's

Leon TV staat los: het werkt zonder de andere diensten. Eigenaarschap is gescheiden. Leon TV schrijft alleen in de
eigen bibliotheek (`/appdata/media`), gebruikt een eigen downloadcategorie (`leontv`) en configureert geen
downloadclient, indexer of andermans mediamap.

Legenda: **geverifieerd** = getest tegen echte code of een lokale nabootsing in deze repo; **contract gelezen** =
afgestemd op documentatie/code van de andere repo, niet live getest; **voorstel** = vraagt een wijziging elders.

| Repo | Koppeling | Status |
|------|-----------|--------|
| jelly-leon (Jellyfin) | M3U-tuner `GET /api/v1/jellyfin/live.m3u?token=`, XMLTV `GET /api/v1/jellyfin/xmltv.xml?token=`, bibliotheek in Jellyfin-indeling met NFO + beelden, optioneel `POST {jellyfin}/Library/Refresh` | formaat **geverifieerd** in de E2E-test (M3U/XMLTV/NFO); tegen een echte Jellyfin **niet getest** |
| jelly-leon (Jelly Leon) | zenderplannen via `GET /api/v1/jellyfin/channels`, gids via `GET /api/v1/jellyfin/epg`, live-HLS `GET /live/{zender}/index.m3u8`, kijkstatus `POST /api/v1/media/{id}/state` | lokale API **geverifieerd**; Jelly Leon gebruikt dit nog niet (zie voorstel J1) |
| jelly-leon-web / -clients | dezelfde lokale API (zenders, opnames, zoeken, besturing) | **contract gelezen**; geen wijziging gebouwd |
| appstore-en-fork | `deploy/manifest/leon-tv.manifest.yaml` | **geverifieerd**: `python -m appstore.manifest.cli validate --strict` → GELDIG (digest volgt bij release) |
| ai-server-manager (Hub) | inschrijving `POST {HUB_URL}/api/v1/services/enroll`, events `POST /api/v1/events/inbox`, connector `/connector/v1/health` en `/connector/v1/discover` | connector-eindpunten **geverifieerd** (lokaal); inschrijving en events **niet gebouwd** (voorstel H1) |
| home-control-hub / my_house | `POST /api/v1/home/commands/start-recording`, `POST /api/v1/home/commands/stop-recording`, `GET /api/v1/home/state` | eindpunten **geverifieerd** (lokaal); my_house heeft geen tv-status-API (voorstel M1) |
| media-guard-ultimate | geen. MediaGuard is eigenaar van de mediabibliotheek en de clientinstellingen; Leon TV raakt die niet aan | **contract gelezen** |
| media-source-optimizer | geen. MSO beheert indexers/jobs via changesets en scoort geen tv-bronnen; bronscore blijft in Leon TV | **contract gelezen** |
| zoeken-en-personal-ai | lokaal zoeken in Leon TV (`GET /api/v1/search`); zoeken kent alleen `files|immich|jellyfin|logs` | **contract gelezen**; voorstel Z1 |
| ai-server-manager (modellen) | optionele STT via `ai.transcribe_url` (OpenAI-compatibel, bijv. een lokale stt-app) | code aanwezig; tegen een echte STT **niet getest** |
| jelly-leon-platform | geen eigen koppeling nodig | **contract gelezen** |

## Voorstellen voor wijzigingen in andere repo's (niet uitgevoerd)

- **P1 (ai-server-manager, PLATFORM_CONTRACTEN.md):** poort 30470 toewijzen aan `leon-tv`.
- **H1 (tv-source-guard zelf, later):** Hub-inschrijving met `HUB_URL`/`HUB_ENROLLMENT_TOKEN` en events
  (`recording.started`, `recording.failed`, `source.retired`) naar de Hub-inbox in plaats van alleen WebSocket.
- **J1 (jelly-leon):** in de Live TV-instellingen de M3U- en XMLTV-URL van Leon TV vooraf invullen, of een
  widget die `GET /api/v1/jellyfin/channels` toont.
- **Z1 (zoeken-en-personal-ai):** een bron `kind: leontv` die `GET /api/v1/search` aanroept met een viewer-token.
- **M1 (my_house):** een tv-statusbron die `GET /api/v1/home/state` leest (kamer-koppeling in my_house).
- **MG1 (media-guard-ultimate):** de dataset `leon_tv_media` als alleen-lezen bron herkennen, zodat MediaGuard er
  niet in gaat opruimen.
