# Leon TV installeren op TrueNAS (Custom App)

Status: **niet gevalideerd op een echte NAS**. Het image is lokaal gebouwd en getest; de stappen hieronder volgen het
formulier van TrueNAS 24.10+ (Apps → Discover → Custom App).

## 1. Datasets

Maak twee datasets, eigenaar `apps` (568:568):

| Dataset (voorbeeld)           | Koppelen op       | Inhoud |
|-------------------------------|-------------------|--------|
| `tank/apps/leon-tv`           | `/appdata`        | database, `config/`, geheimen, cache, logboek |
| `tank/media/leon-tv`          | `/appdata/media`  | bibliotheek `recordings/` en `imports/` (Jellyfin-indeling) |

## 2. Formulier

| Veld | Waarde |
|------|--------|
| Image repository / tag | `ghcr.io/lvos04/tv-source-guard` / `0.1.0` (digest `sha256:d3ecbd0f51bb6f0467b047362e43b0924de385da4ccfa59fefe0d346872eac71`, openbaar) |
| Container entrypoint / command | leeg laten (image start `leontv serve`) |
| Timezone | tijdzone van de NAS (bijv. `Europe/Amsterdam`) |
| Environment | niets verplicht. Optioneel: `LEONTV_PUBLIC_BASE_URL=http://<nas>:30470` (voor M3U-links) |
| Ports | host `30470` → container `30470` TCP (voorstel; past naast de platformpoorten 30400–30460) |
| Storage | host path `tank/apps/leon-tv` → `/appdata`; host path `tank/media/leon-tv` → `/appdata/media` |
| Security | User/Group 568/568, geen privileged, geen extra capabilities |
| Resources | 2 CPU, 1024 MiB (meer bij veel gelijktijdige opnames met transcoderen) |

Na de eerste start staat het beheertoken in `/appdata/config/admin_token` (0600). Lezen via de shell van de app:
`leontv admin-token`. Open `http://<nas>:30470/` en plak het token.

## 3. Optioneel: tuners en capture

Alleen toevoegen als de hardware er is (Edit → Devices):

| Hardware | Host device → container device | Extra |
|----------|--------------------------------|-------|
| DVB-T/C/S-kaart | `/dev/dvb` → `/dev/dvb` | groep `video` (44) toevoegen aan de app |
| Capturekaart (V4L2) | `/dev/video0` → `/dev/video0` | groep `video` (44) |
| Geluid van capture | `/dev/snd` → `/dev/snd` | groep `audio` (29) |

SAT>IP, HDHomeRun en Enigma2 gaan via het LAN en hebben geen devices nodig. Stel ze in als provider
(UI → Bronnen) of in `/appdata/config/live-source-providers.yaml`.

## 4. Instellingen en geheimen

- `/appdata/config/settings.yaml`: tijdzone, opvulling, opslagbudget, SABnzbd/qBittorrent/Jellyfin (zie
  `data/examples/settings.example.yaml`). Onbekende sleutels weigert de app.
- `/appdata/config/secrets.yaml` (0600): wachtwoorden en API-sleutels. In instellingen en providers staat alleen
  een verwijzing `${NAAM}`; de waarde komt nooit in de database of het logboek.
- `/appdata/config/live-source-providers.yaml`: eigen bronlijsten (voorbeeld in `data/examples/`). Er worden geen
  bronnen meegeleverd.
- `/appdata/config/epg/*.xml`: lokale XMLTV-gidsen; of `epg_sources` in settings.yaml.

## 5. Jellyfin (Jelly Leon)

1. Koppel in de Jellyfin-app de dataset `tank/media/leon-tv` **alleen-lezen** op bijv. `/media/leon-tv` en voeg
   `recordings/` (en `imports/`) toe als bibliotheek van het type *Shows*.
2. Maak in Leon TV een viewer-token (UI of `POST /api/v1/tokens` met rol `viewer`).
3. Jellyfin → Live TV → Tuner toevoegen → M3U: `http://<nas>:30470/api/v1/jellyfin/live.m3u?token=<viewer-token>`.
4. Jellyfin → Live TV → TV-gids → XMLTV: `http://<nas>:30470/api/v1/jellyfin/xmltv.xml?token=<viewer-token>`.
5. Optioneel automatisch herscannen: `jellyfin: {url, api_key: ${JELLYFIN_API_KEY}}` in settings.yaml.

## 6. Bijwerken en terugzetten

1. Maak een snapshot van beide datasets.
2. Edit → nieuwe image-tag → Save. Het schema wordt bij de start bijgewerkt; lopende opnames worden na de herstart
   hervat (het gat wordt als `partial` vastgelegd).
3. Terug naar een oudere versie: snapshot van `/appdata` terugzetten, dan pas de oude tag kiezen.

## 7. Controle na installatie

- `http://<nas>:30470/readyz` geeft `{"status":"ready"}`.
- UI → Start → proefrun met een zender: toont bronkeuze en geplande opnames zonder iets te schrijven.
- `http://<nas>:30470/metrics` geeft Prometheus-metingen (`leon_tv_*`).
