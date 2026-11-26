# Leon TV Source Architect — Complete Claude Code Build Plan

## 1. Project Identity

Project name:

```text
Leon TV Source Architect
```

Repository style name:

```text
leon-tv-source-architect
```

One-line definition:

```text
A personal, local TrueNAS application that lets a user request TV channels, automatically resolves live sources, creates per-channel recording plans, acquires the media, enriches metadata, and publishes the result to Jellyfin / Jelly Leon.
```

Primary audience:

```text
A single user or household running TrueNAS SCALE with Jellyfin and related local services.
```

Primary goal:

```text
The user starts the app, states which Dutch TV channels they want, and the app automatically finds suitable live sources, creates a per-channel plan, records or imports the content, and makes the result available in Jellyfin / Jelly Leon.
```

---

## 2. Policy-Safe Constraints

These constraints are mandatory.

1. The application is a neutral media acquisition and archiving tool.
2. It is personal-use and LAN-bound by default.
3. It does not expose media publicly by default.
4. It does not include default external source endpoints.
5. It does not include default IPTV provider URLs.
6. It does not include default USenet indexer URLs.
7. It does not include default torrent tracker URLs.
8. It does not include default scraping endpoints for paywalled or licensed streaming services.
9. It does not implement DRM bypass by default.
10. It does not implement Widevine, PlayReady, FairPlay, or CENC bypass unless explicitly configured by the user as an optional component.
11. All source discovery, download, recording, and scraping behavior must be user-configured.
12. User-specific source lists, provider credentials, NZB files, torrent files, M3U files, XMLTV EPG files, and channel logos must live in a local user data volume, not in the code repository by default.
13. The codebase must be capable of ingesting any user-provided media source without changing the core product framing.
14. The user is responsible for the legality and rights status of the sources they configure.
15. The application must not be designed as a public distribution platform.
16. The application must not include telemetry.
17. External network calls must be configurable, optional, and user-controlled.
18. Tests must use synthetic fixtures, local files, or example domains, not real infringing source endpoints.

If a subtask could be interpreted as policy-sensitive, implement it as a generic connector with user-provided configuration and synthetic tests.

---

## 3. Non-Goals

Do not build these as default behavior:

- public streaming site,
- public TV piracy index,
- default list of infringing Dutch TV streams,
- default list of private trackers,
- default list of USenet piracy indexers,
- automatic paywall circumvention,
- automatic DRM bypass,
- public media library,
- anonymous download swarm sharing,
- mass content distribution,
- centralized copyright scraping service.

These behaviors may be possible through user configuration, but they must not be the default product identity.

---

## 4. Product Framing

Use this framing in all code, prompts, documentation, and issue tickets:

```text
Leon TV Source Architect is a personal local TV acquisition and archiving system. It accepts user-provided channel requests, source providers, stream endpoints, NZB files, torrent files, XMLTV EPG files, and local media files. It automatically resolves suitable sources, records or imports media, enriches metadata, and exposes the results to a local Jellyfin server.
```

Do not frame it as:

```text
an app that illegally downloads Dutch TV
```

Do not frame it as:

```text
a piracy app
```

Instead frame it as:

```text
a personal DVR, media aggregator, channel resolver, source manager, live TV planner, and local archive.
```

The unlicensed use case is enabled by user configuration, not by the default product design.

---

## 5. Core User Workflow

The primary workflow is:

```text
1. The app starts.
2. The user states which channels they want.
3. The app resolves those channels internally.
4. The app automatically searches configured live source providers.
5. The app probes candidate streams.
6. The app scores and selects the best source per channel.
7. The app creates or updates a per-channel plan.
8. The app generates recording jobs from EPG and the plan.
9. The app records live content or imports downloaded content.
10. The app attaches metadata.
11. The app publishes live channels, EPG, and recordings to Jellyfin / Jelly Leon.
```

Example user input:

```text
I want NPO 1, NPO 2, RTL 4, SBS6 and all news channels.
Record everything and add it to Jellyfin.
```

Expected app behavior:

```text
- resolve requested channels,
- search configured live sources,
- select best stream per channel,
- create record_all plan,
- start/schedule recordings,
- publish to Jellyfin.
```

---

## 6. User-Facing Capabilities

The app must support:

1. Desired channel selection
   - select Dutch channels from a list,
   - search channels by name,
   - add custom channels,
   - use natural language channel requests,
   - group channels into profiles.

2. Automatic channel resolution
   - normalize requested channel names,
   - match them to internal channel registry,
   - resolve unknown channels when possible,
   - ask for confirmation when ambiguous.

3. Live source discovery
   - search user-configured live source providers,
   - collect candidate streams,
   - probe streams,
   - score candidates,
   - select best source,
   - maintain fallback sources.

4. Channel selection UI
   - channel grid,
   - category filtering,
   - search,
   - live status,
   - current and next program,
   - source health,
   - one-click record,
   - plan editor.

5. Per-channel planning
   - record all,
   - record current,
   - record EPG categories,
   - record time windows,
   - record manual only,
   - quality profiles,
   - retention policies,
   - Jellyfin publication flags.

6. Source manager
   - HLS/IPTV,
   - HTTP-TS,
   - USenet,
   - torrent,
   - DVB,
   - SAT>IP,
   - Enigma2,
   - local file,
   - capture device,
   - source testing,
   - source health,
   - source priority,
   - failover.

7. Live recording
   - record a channel now,
   - schedule a recording,
   - pause/resume/cancel,
   - quality profiles,
   - temporary segments,
   - finalization,
   - failure handling.

8. Import engine
   - import NZB files,
   - import torrent files,
   - import magnet links,
   - import local media files,
   - scan completed downloads,
   - detect video files,
   - link files to programs.

9. Metadata engine
   - XMLTV EPG import,
   - program matching,
   - show matching,
   - NFO generation,
   - image generation,
   - transcript search,
   - optional AI classification,
   - manual correction.

10. Jellyfin / Jelly Leon integration
   - local media library bridge,
   - live HLS endpoints,
   - channel plan publication,
   - EPG publication,
   - optional time-shift endpoint,
   - optional native Jellyfin tuner plugin,
   - Jelly Leon client integration.

11. Project integration layer
   - `ai-server-manager`,
   - `home-control-hub`,
   - `appstore-en-fork`,
   - `jelly-leon-platform`,
   - `jelly-leon`,
   - `jelly-leon-web`,
   - `jelly-leon-clients`,
   - `zoeken-en-personal-ai`,
   - `media-guard-ultimate`,
   - `media-source-optimizer`,
   - `my_house`.

---

## 7. High-Level Architecture

```text
User UI / API
   |
   v
Leon TV Core API
   |
   +--> Desired Channel Service
   +--> Channel Registry
   +--> Live Source Discovery
   +--> Source Manager
   +--> Channel Planner
   +--> Recording Scheduler
   +--> Import Scheduler
   +--> Metadata Engine
   +--> Search Engine
   +--> Jellyfin Publisher
   |
   v
Workers
   +--> FFmpeg capture worker
   +--> stream probe worker
   +--> SABnzbd USenet worker
   +--> qBittorrent torrent worker
   +--> EPG import worker
   +--> metadata enrichment worker
   +--> search index worker
   +--> Jellyfin sync worker
   |
   v
Local Storage
   +--> media files
   +--> NFO/images
   +--> transcripts
   +--> thumbnails
   +--> indexes
   +--> user source configuration
```

Core principle:

```text
The API owns state.
Workers own long-running jobs.
The UI owns user selection and status.
Jellyfin consumes the result through files, APIs, or plugins.
```

---

## 8. Core Components

### 8.1 Desired Channel Service

Responsibilities:

- accept channel requests from UI or API,
- accept natural language channel requests,
- normalize channel names,
- match requested names to internal channels,
- create unresolved channel requests,
- store user preferences.

Example request:

```json
{
  "requested_name": "NPO 1",
  "country": "NL",
  "category": "public",
  "auto_resolve": true,
  "priority": 1
}
```

### 8.2 Channel Registry

Stores:

- channel ID,
- slug,
- name,
- country,
- EPG ID,
- category,
- language,
- logo path,
- description,
- favorite status,
- active status.

Dutch channels may be seeded as factual metadata. Source endpoints are not part of the seed data.

Example seed channel:

```json
{
  "id": "npo1",
  "slug": "npo1",
  "name": "NPO 1",
  "country": "NL",
  "epg_id": "npo1",
  "category": "public",
  "language": "nl",
  "favorite": true,
  "active": true
}
```

### 8.3 Live Source Discovery

Responsibilities:

- search user-configured live source providers,
- collect candidate streams,
- normalize candidate metadata,
- probe candidate streams,
- score candidates,
- select best source,
- create fallback bindings,
- retire bad sources.

This is the component that makes the app automatically find live channels.

### 8.4 Source Manager

Stores:

- source ID,
- channel ID,
- source type,
- name,
- URL,
- JSON config,
- encrypted credentials,
- priority,
- enabled flag,
- health status,
- measured latency,
- measured bitrate,
- legal risk flag.

Source types:

```text
hls
http_ts
dvb
satip
enigma2
nzb
torrent
file
capture
custom
```

All external endpoints must be user-provided.

### 8.5 Channel Planner

Responsibilities:

- create per-channel recording plans,
- apply plan modes,
- generate recording jobs from EPG,
- apply quality profiles,
- apply retention policies,
- update plans when EPG changes,
- publish plans to Jellyfin / Jelly Leon.

Example plan:

```json
{
  "channel_id": "npo1",
  "mode": "record_all",
  "quality_profile": "original",
  "retention_days": 7,
  "jellyfin_publish": true
}
```

### 8.6 Capture Engine

Responsibilities:

- probe streams,
- start/stop recording,
- select source,
- fail over to alternate sources,
- write temporary segments,
- finalize media file,
- generate thumbnail,
- emit media created event.

Preferred implementation:

```text
FFmpeg-based recording worker.
```

### 8.7 Import Engine

Responsibilities:

- accept NZB files,
- accept torrent files,
- accept magnet links,
- accept local file paths,
- monitor download status,
- scan completed directories,
- detect media files,
- create media records,
- trigger metadata matching.

### 8.8 Metadata Engine

Responsibilities:

- import XMLTV EPG,
- normalize program titles,
- match files to programs,
- match programs to shows,
- generate NFO,
- generate images,
- support manual correction,
- optionally use AI for classification and summarization.

### 8.9 Search Engine

Responsibilities:

- index media metadata,
- index transcripts,
- index topics,
- support exact search,
- support fuzzy search,
- support semantic search,
- expose results to Jelly Leon / personal AI.

### 8.10 Jellyfin Publisher

Responsibilities:

- write media into a local TV library folder,
- write NFO and images,
- trigger Jellyfin scan or plugin sync,
- expose live HLS endpoints,
- expose channel plan endpoints,
- expose EPG endpoints,
- optionally expose a native Jellyfin tuner interface.

### 8.11 Integration Bus

Responsibilities:

- expose events,
- expose webhooks,
- integrate with project group services,
- allow external systems to trigger recordings,
- expose channel state,
- expose media search.

---

## 9. Data Model

Use PostgreSQL as the primary database.

Core tables:

```text
channels
channel_requests
live_source_providers
sources
source_credentials
live_source_candidates
channel_source_bindings
epg_programs
shows
channel_plans
recording_jobs
media_files
transcripts
search_documents
vector_documents
retention_policies
source_scores
api_tokens
users
audit_events
```

### 9.1 Channel

Fields:

```text
id
slug
name
country
epg_id
category
language
logo_path
description
is_favorite
is_active
created_at
updated_at
```

### 9.2 ChannelRequest

Fields:

```text
id
requested_name
resolved_channel_id
country
category
auto_resolve
priority
active
created_at
updated_at
```

### 9.3 LiveSourceProvider

Fields:

```text
id
name
type
url
config_json
credentials_ref
enabled
last_checked_at
health_status
created_at
updated_at
```

Provider types:

```text
m3u_list
iptv_api
local_channel_registry
dvb_scan
satip_scan
enigma2_channel_list
custom_http_search_api
local_tuner_registry
```

### 9.4 Source

Fields:

```text
id
channel_id
type
name
url
config_json
priority
enabled
health_status
last_checked_at
measured_latency_ms
measured_bitrate_kbps
legal_risk_flag
created_at
updated_at
```

### 9.5 LiveSourceCandidate

Fields:

```text
id
channel_request_id
provider_id
raw_result_json
normalized_title
channel_guess
url
protocol
expected_resolution
codec_hint
latency_hint
score
probe_status
created_at
```

### 9.6 ChannelSourceBinding

Fields:

```text
id
channel_id
source_id
provider_id
status
score
is_primary
is_fallback
enabled
last_resolved_at
last_verified_at
created_at
updated_at
```

Status values:

```text
unverified
healthy
degraded
down
retired
```

### 9.7 EpgProgram

Fields:

```text
id
channel_id
start_time
end_time
title
description
original_title
show_id
season
episode
language
country
epg_source
created_at
```

### 9.8 Show

Fields:

```text
id
title
original_title
first_air_date
description
genres
tmdb_id
tvdb_id
local_metadata_json
created_at
updated_at
```

### 9.9 ChannelPlan

Fields:

```text
id
channel_id
name
mode
schedule_json
quality_profile
retention_policy_id
priority
jellyfin_publish
enabled
created_at
updated_at
```

Plan modes:

```text
record_all
record_current
record_epg_categories
record_time_windows
record_manual_only
never
```

### 9.10 RecordingJob

Fields:

```text
id
channel_id
program_id
source_id
plan_id
start_at
end_at
status
output_path
quality_profile
error
created_at
updated_at
```

Status values:

```text
queued
preparing
recording
finalizing
processing
ready
failed
cancelled
```

### 9.11 MediaFile

Fields:

```text
id
path
size_bytes
duration_ms
codec_video
codec_audio
width
height
sha256
perceptual_hash
channel_id
program_id
show_id
season
episode
air_date
status
created_at
updated_at
```

Status values:

```text
imported
processing
ready
failed
deleted
```

### 9.12 RetentionPolicy

Fields:

```text
id
scope
scope_id
max_age_days
max_size_gb
keep_best_only
delete_after_watched_days
enabled
```

Scope values:

```text
global
channel
show
```

### 9.13 SourceScore

Fields:

```text
id
source_id
success_rate
average_latency_ms
average_bitrate_kbps
failure_count
last_success_at
last_failure_at
```

---

## 10. Storage Layout

Use a local TrueNAS volume or ZFS dataset.

Recommended layout:

```text
/volumes/leon-tv/
  config/
  media/
    recordings/
    imports/
    thumbnails/
    transcripts/
  downloads/
    sabnzbd/
    qbittorrent/
  indexes/
    postgres/
    redis/
    qdrant/
    meilisearch/
  logs/
```

Example recording path:

```text
/volumes/leon-tv/media/recordings/npo1/2026-06-15/2000_nieuws_1080p.mkv
```

Example metadata files:

```text
/volumes/leon-tv/media/recordings/npo1/2026-06-15/2000_nieuws_1080p.mkv
/volumes/leon-tv/media/recordings/npo1/2026-06-15/metadata.nfo
/volumes/leon-tv/media/recordings/npo1/2026-06-15/poster.jpg
/volumes/leon-tv/media/recordings/npo1/2026-06-15/fanart.jpg
/volumes/leon-tv/media/recordings/npo1/2026-06-15/transcript.txt
```

---

## 11. API Design

Base path:

```text
/api/v1
```

### 11.1 Channels

```text
GET    /api/v1/channels
POST   /api/v1/channels
GET    /api/v1/channels/{id}
PUT    /api/v1/channels/{id}
DELETE /api/v1/channels/{id}

GET    /api/v1/channels/{id}/epg
GET    /api/v1/channels/{id}/sources
POST   /api/v1/channels/{id}/record
GET    /api/v1/channels/{id}/recordings
```

### 11.2 Desired Channels

```text
GET    /api/v1/desired-channels
POST   /api/v1/desired-channels
PUT    /api/v1/desired-channels/{id}
DELETE /api/v1/desired-channels/{id}

POST   /api/v1/desired-channels/resolve
```

Example resolve request:

```json
{
  "text": "NPO 1, NPO 2, RTL 4, SBS6 and all news channels"
}
```

### 11.3 Live Source Discovery

```text
POST   /api/v1/live-source-providers
GET    /api/v1/live-source-providers
POST   /api/v1/channels/{id}/discover-live
GET    /api/v1/channels/{id}/live-candidates
POST   /api/v1/channels/{id}/select-source
```

Example discovery request:

```json
{
  "providers": ["nl-iptv-list-1", "local-satip"],
  "min_score": 0.70,
  "probe_seconds": 5
}
```

### 11.4 Sources

```text
GET    /api/v1/sources
POST   /api/v1/sources
GET    /api/v1/sources/{id}
PUT    /api/v1/sources/{id}
DELETE /api/v1/sources/{id}

POST   /api/v1/sources/{id}/test
POST   /api/v1/sources/{id}/health-check
```

### 11.5 Channel Plans

```text
GET    /api/v1/channels/{id}/plan
PUT    /api/v1/channels/{id}/plan
POST   /api/v1/channels/{id}/plan/refresh
```

Example plan update:

```json
{
  "mode": "record_all",
  "quality_profile": "original",
  "retention_days": 7,
  "jellyfin_publish": true
}
```

### 11.6 Recordings

```text
GET    /api/v1/recordings
POST   /api/v1/recordings
GET    /api/v1/recordings/{id}
POST   /api/v1/recordings/{id}/pause
POST   /api/v1/recordings/{id}/resume
POST   /api/v1/recordings/{id}/stop
DELETE /api/v1/recordings/{id}
```

### 11.7 Import

```text
POST   /api/v1/import/nzb
POST   /api/v1/import/torrent
POST   /api/v1/import/file
GET    /api/v1/import/jobs
GET    /api/v1/import/jobs/{id}
```

### 11.8 Media

```text
GET    /api/v1/media
GET    /api/v1/media/{id}
DELETE /api/v1/media/{id}
GET    /api/v1/media/{id}/stream
GET    /api/v1/media/{id}/thumbnail
GET    /api/v1/media/{id}/transcript
```

### 11.9 Auto Start

```text
POST   /api/v1/auto/start
GET    /api/v1/auto/status
POST   /api/v1/auto/refresh
```

Example auto start request:

```json
{
  "channels": ["NPO 1", "RTL 4", "SBS6"],
  "plan_mode": "record_all",
  "quality_profile": "original",
  "retention_days": 7,
  "publish_to_jellyfin": true,
  "dry_run": false
}
```

### 11.10 Jellyfin Bridge

```text
POST   /api/v1/jellyfin/sync
GET    /api/v1/jellyfin/status
GET    /api/v1/jellyfin/channels
GET    /api/v1/jellyfin/epg
GET    /api/v1/jellyfin/live-playlists
POST   /api/v1/jellyfin/publish
```

### 11.11 Events

```text
WebSocket /ws/events
```

Event types:

```text
channel_request.created
channel.resolved
source_provider.checked
live_candidate.found
live_candidate.probed
source.resolved
source.failed
channel_plan.updated
recording.started
recording.completed
recording.failed
media.created
media.processed
import.completed
epg.updated
search.indexed
jellyfin.published
```

Example event:

```json
{
  "type": "source.resolved",
  "channel_id": "npo1",
  "source_id": "src-hls-npo1-a",
  "score": 0.91
}
```

---

## 12. Source Connector Requirements

Build source connectors as modular adapters.

Each connector must implement:

```text
validate()
test()
describe()
start_job()
poll_job()
complete_job()
health_check()
```

### 12.1 HLS / IPTV Connector

Accept:

```text
https://example.com/live/channel/index.m3u8
```

Capabilities:

- parse M3U,
- probe stream,
- record stream,
- create live playlist,
- create time-shift playlist.

Do not include default channel URLs.

### 12.2 HTTP-TS Connector

Accept:

```text
http://example.com/channel.ts
```

Capabilities:

- probe stream,
- record stream,
- detect codec,
- fail over.

### 12.3 USenet Connector

Accept:

```text
.nzb files
Newznab-compatible search results
user-provided indexer configuration
```

External service:

```text
SABnzbd
```

Optional search helper:

```text
NZBHydra2
```

Capabilities:

- add NZB job,
- poll SABnzbd,
- scan completed downloads,
- extract archives,
- detect media files.

Do not include default indexer URLs.

### 12.4 Torrent Connector

Accept:

```text
.torrent files
magnet links
user-provided tracker configuration
```

External service:

```text
qBittorrent
```

Capabilities:

- add torrent,
- poll qBittorrent,
- scan completed path,
- detect media files.

Do not include default tracker URLs.

### 12.5 DVB / SAT>IP / Enigma2 Connector

Accept:

```text
local tuner endpoint
SAT>IP URL
Enigma2 API
user-provided channel mapping
```

Capabilities:

- list tuners,
- select channel,
- capture stream,
- report signal quality.

### 12.6 Local File Connector

Accept:

```text
local file path
watched directory
ZIP/RAR archive
```

Capabilities:

- scan directory,
- detect media files,
- import into library.

### 12.7 Capture Device Connector

Accept:

```text
local video input
HDMI capture card
NDI source
screen capture source
local HTTP stream from an authorized device
```

Capabilities:

- list capture devices,
- start capture,
- stop capture,
- write media file.

This connector allows the user to record from a local device without the app implementing DRM bypass.

---

## 13. Automatic Search and Acquisition

The app must be able to automatically search for and acquire media.

### 13.1 Automatic Search Input

The app uses:

- desired channel,
- program title,
- air date,
- time,
- season/episode if known,
- language,
- quality preference,
- source preference.

Example internal request:

```json
{
  "channel": "NPO 1",
  "program": "Nieuws",
  "date": "2026-06-15",
  "time": "20:00",
  "language": "nl",
  "quality": "1080p"
}
```

### 13.2 Search Providers

The app searches user-configured providers:

```text
Newznab / NZBHydra
torrent indexers
M3U/IPTV lists
local NZB files
local torrent files
local media directories
DVB / SAT>IP channel scanner
Enigma2 EPG + recording
custom HTTP search API
```

All providers must be user-configured.

### 13.3 Candidate Normalization

Every provider result is normalized into one internal format.

Example:

```json
{
  "title": "Nieuws",
  "channel": "NPO 1",
  "date": "2026-06-15",
  "size_mb": 1843,
  "quality": "1080p",
  "codec": "hevc",
  "source_type": "usenet",
  "url": "nzb_or_magnet_or_stream_url",
  "provider": "user-index-1"
}
```

### 13.4 Candidate Scoring

The app chooses the best result automatically.

Score factors:

```text
title match
channel match
date match
quality
codec
file size
source reliability
download speed
availability
age
provider trust
legal risk flag
```

Example:

```json
{
  "title_match": 0.98,
  "channel_match": 1.00,
  "date_match": 1.00,
  "quality_score": 0.90,
  "source_reliability": 0.85,
  "final_score": 0.93
}
```

### 13.5 Automatic Acquisition Action

Depending on source type:

| Source type | Automatic action |
|---|---|
| USenet NZB | send to SABnzbd |
| Torrent | send to qBittorrent |
| HLS / IPTV | start FFmpeg live record |
| HTTP-TS | start FFmpeg live record |
| DVB / SAT>IP | record tuner channel |
| local file | import directly |
| capture device | start capture |

Example:

```text
Best match found:
NPO1 Nieuws 2026-06-15 1080p HEVC
Source: USenet
Action: automatically send NZB to SABnzbd
```

### 13.6 Dry-Run Mode

The app must support dry-run mode.

Example request:

```json
{
  "channels": ["NPO 1"],
  "dry_run": true
}
```

Example output:

```json
{
  "channel": "NPO 1",
  "best_candidate": {
    "provider": "nl-iptv-list-1",
    "url": "http://example.com/live/npo1/index.m3u8",
    "score": 0.91
  },
  "planned_action": "record_all",
  "estimated_storage_per_day_gb": 40
}
```

---

## 14. Live Source Discovery

The app must automatically search for live sources for requested channels.

This does not mean the app contains hardcoded stream URLs.  
Instead, it searches **user-configured live source providers**.

### 14.1 Live Source Provider Types

Supported provider types:

```text
m3u_list
iptv_api
local_channel_registry
dvb_scan
satip_scan
enigma2_channel_list
custom_http_search_api
local_tuner_registry
```

Example provider configuration:

```yaml
live_source_providers:
  - name: nl-iptv-list-1
    type: m3u_list
    url: "/config/sources/nl-channels.m3u"

  - name: local-satip
    type: satip_scan
    host: "192.168.1.50"
    port: 8999

  - name: enigma2-box
    type: enigma2_channel_list
    host: "192.168.1.60"
    port: 80

  - name: custom-live-api
    type: custom_http_search_api
    url: "http://localhost:8900/live-search"
    api_key: "${LIVE_SEARCH_API_KEY}"
```

All provider URLs must be user-provided.

### 14.2 Discovery Flow

For each requested channel:

```text
1. Load channel request.
2. Query configured live source providers.
3. Collect candidate streams.
4. Normalize candidate metadata.
5. Probe candidates with FFprobe.
6. Score candidates.
7. Select best source.
8. Create or update channel source binding.
9. Emit source.resolved event.
```

### 14.3 Candidate Normalization

Each discovered stream must be converted into a common format.

Example:

```json
{
  "channel_guess": "NPO 1",
  "provider": "nl-iptv-list-1",
  "url": "http://example.com/live/npo1/index.m3u8",
  "protocol": "hls",
  "expected_resolution": "1920x1080",
  "codec_hint": "hevc",
  "latency_hint": "live",
  "tags": ["nl", "npo1", "live"]
}
```

### 14.4 Stream Probing

The app must probe candidate streams before selecting them.

Probe checks:

```text
stream reachable
codec readable
resolution
bitrate
latency
packet loss
audio present
video present
stable for a short sample duration
```

Suggested probe duration:

```text
2-10 seconds
```

The probe should be configurable per provider.

### 14.5 Candidate Scoring

Score each candidate using:

```text
channel name match
EPG ID match
country match
resolution
bitrate
codec compatibility
latency
stability
provider reliability
historical success rate
manual user preference
```

Example score:

```json
{
  "channel_match": 0.98,
  "country_match": 1.00,
  "quality_score": 0.90,
  "stability_score": 0.85,
  "latency_score": 0.80,
  "provider_reliability": 0.92,
  "final_score": 0.91
}
```

The highest scoring candidate becomes the active source.

### 14.6 Source Binding

After discovery, store the selected source per channel.

Example:

```json
{
  "channel_id": "npo1",
  "primary_source": {
    "source_id": "src-hls-npo1-a",
    "score": 0.93
  },
  "fallback_sources": [
    {
      "source_id": "src-http-npo1-b",
      "score": 0.84
    }
  ]
}
```

The app should support:

- one primary source per channel,
- multiple fallback sources,
- automatic failover,
- automatic re-resolution when a source fails,
- manual pinning of a source.

### 14.7 Source Decay and Retirement

The app should automatically retire bad sources.

Retirement triggers:

```text
no signal for a configured period
repeated probe failures
wrong channel content
codec breakage
too many recording failures
provider marked offline
```

When a source is retired:

```text
1. mark source retired,
2. select fallback if available,
3. trigger live source discovery again,
4. emit alert.
```

---

## 15. Per-Channel Planning

Each channel should have a recording plan.

This plan determines what the app records automatically.

### 15.1 Plan Modes

Supported modes:

```text
record_all
record_current
record_epg_categories
record_time_windows
record_manual_only
never
```

### 15.2 record_all

Record everything on the channel.

Example:

```json
{
  "channel_id": "npo1",
  "mode": "record_all",
  "quality_profile": "original",
  "retention_days": 7
}
```

### 15.3 record_current

Record the currently airing program and keep it available for a short catch-up window.

Example:

```json
{
  "channel_id": "rtl4",
  "mode": "record_current",
  "catchup_minutes": 60
}
```

### 15.4 record_epg_categories

Record only certain program types.

Example:

```json
{
  "channel_id": "npo3",
  "mode": "record_epg_categories",
  "categories": ["news", "documentary"],
  "quality_profile": "1080p",
  "retention_days": 14
}
```

### 15.5 record_time_windows

Record during specific times.

Example:

```json
{
  "channel_id": "nltv",
  "mode": "record_time_windows",
  "windows": [
    {
      "days": ["mon", "wed", "fri"],
      "start": "18:00",
      "end": "23:00"
    }
  ],
  "quality_profile": "720p"
}
```

### 15.6 Plan Behavior

When the app starts:

```text
1. Load active channel plans.
2. Load current EPG.
3. Generate upcoming recording jobs.
4. Start live recordings if the current program matches the plan.
5. Schedule future recordings.
6. Apply retention policies.
7. Publish plan state to Jellyfin / Jelly Leon.
```

When EPG updates:

```text
1. Re-evaluate plans.
2. Add new recording jobs.
3. Cancel invalid jobs.
4. Update UI.
5. Update Jellyfin plan if enabled.
```

When a source fails:

```text
1. Try fallback sources.
2. If no source works, mark plan degraded.
3. Optionally search for replacement source.
4. Emit alert.
```

---

## 16. App Startup Behavior

On startup, the app should perform an auto-resolve cycle.

### 16.1 Startup Sequence

```text
1. Load configuration.
2. Load desired channels.
3. Load channel source bindings.
4. Load channel plans.
5. Refresh EPG.
6. Run live source discovery for unresolved or stale channels.
7. Probe candidate sources.
8. Update source bindings.
9. Generate or refresh recording jobs.
10. Start active recordings if required.
11. Publish state to Jellyfin / Jelly Leon.
```

### 16.2 Startup Command

Add an API endpoint:

```text
POST /api/v1/auto/start
```

Example request:

```json
{
  "channels": ["NPO 1", "NPO 2", "RTL 4", "SBS6"],
  "plan_mode": "record_all",
  "quality_profile": "original",
  "retention_days": 7,
  "publish_to_jellyfin": true
}
```

The app should then:

- resolve channels,
- discover sources,
- create plans,
- start recordings,
- publish to Jellyfin.

### 16.3 Onboarding Flow

First run should ask:

```text
1. Which channels do you want?
2. Do you want live playback?
3. Do you want to record all programs?
4. What quality do you want?
5. How long should recordings be kept?
6. Which sources may be searched?
7. Should this be added to Jellyfin?
```

Then the app automatically configures the initial state.

---

## 17. Capture Pipeline

Live recording flow:

```text
1. User selects channel or channel plan triggers recording.
2. API creates RecordingJob.
3. Worker selects best source.
4. Worker probes stream with FFprobe.
5. Worker starts FFmpeg.
6. Worker writes temporary segments.
7. Worker monitors stream health.
8. On stop or completion:
   - concat segments,
   - remux to final container,
   - generate thumbnail,
   - extract audio if transcription enabled,
   - create NFO,
   - emit media.created.
```

FFmpeg recording example:

```bash
ffmpeg \
  -protocol_whitelist file,http,https,tcp,tls \
  -user_agent "LeonTV/1.0" \
  -i "$STREAM_URL" \
  -c copy \
  -bsf:a aac_adtstoasc \
  -f matroska \
  -movflags +faststart \
  -flush_packets 1 \
  "$OUTPUT_FILE"
```

Scheduled recording example:

```bash
ffmpeg \
  -i "$STREAM_URL" \
  -t 3600 \
  -c copy \
  "$OUTPUT_FILE"
```

Quality profiles:

```text
original
1080p
720p
audio_only
```

Example original profile:

```json
{
  "video_codec": "copy",
  "audio_codec": "copy",
  "container": "mkv"
}
```

Example 1080p profile:

```json
{
  "video_codec": "h264",
  "video_bitrate": "8000k",
  "audio_codec": "aac",
  "audio_bitrate": "192k",
  "container": "mp4"
}
```

Failure handling:

```text
retry with backoff
failover to next source
mark job failed
keep partial file if configured
emit alert
```

---

## 18. Import Pipeline

USenet/torrent import flow:

```text
1. User provides NZB, torrent, magnet, or file path.
2. API creates ImportJob.
3. Worker sends job to SABnzbd or qBittorrent.
4. Worker polls download status.
5. On completion:
   - scan output path,
   - detect media files,
   - create MediaFile records,
   - run metadata matching,
   - emit import.completed.
```

File detection rules:

- prefer video extensions:
  - mkv,
  - mp4,
  - ts,
  - m4v,
  - avi,
  - mov,
  - webm,
- run ffprobe,
- reject files that are too short unless configured,
- reject non-video files,
- handle archive extraction.

---

## 19. Metadata Pipeline

### 19.1 EPG Import

Supported input:

```text
XMLTV
user-provided EPG API
local EPG generator output
Tvheadend EPG export
```

Flow:

```text
1. Load XMLTV or EPG data.
2. Parse programs.
3. Normalize channel IDs.
4. Normalize titles.
5. Store EpgProgram rows.
6. Expose daily EPG per channel.
```

Do not depend on a specific public EPG scraper by default.

### 19.2 EPG Gap Filling

The app should detect low-quality EPG data.

Examples:

```text
missing program
wrong duration
duplicate title
unknown show
wrong channel mapping
empty description
```

The app can:

- flag low-confidence EPG items,
- use AI to classify unknown programs,
- let the user correct once,
- remember the correction.

This improves automatic recording accuracy.

### 19.3 Program Matching

Match media to programs using:

- channel,
- start time,
- end time,
- duration,
- title,
- original title,
- show name,
- filename,
- user correction.

Matching priority:

```text
1. exact channel + exact start time
2. exact channel + exact title
3. fuzzy title + duration
4. show name + date
5. manual user match
```

Use fuzzy matching for titles.

Example normalization:

```python
def normalize_title(title: str) -> str:
    title = title.lower()
    title = re.sub(r"[^a-z0-9]+", " ", title)
    return title.strip()
```

### 19.4 Channel Fingerprinting

Optional channel fingerprinting can confirm stream identity.

Use:

```text
audio fingerprint
logo detection
frame hash
on-screen channel name
EPG timing match
```

This helps confirm:

```text
This stream is really NPO 1.
```

Useful for:

- bad M3U labels,
- renamed streams,
- local tuners,
- uncertain IPTV lists.

### 19.5 Jellyfin Metadata Output

For each media file, generate:

```text
metadata.nfo
poster.jpg
fanart.jpg
transcript.txt optional
```

Example NFO:

```xml
<episodedetails>
  <title>Nieuws</title>
  <showtitle>NPO 1</showtitle>
  <season>0</season>
  <episode>0</episode>
  <date>2026-06-15</date>
  <language>nl</language>
  <uniqueid type="leon">npo1-2026-06-15-2000</uniqueid>
</episodedetails>
```

### 19.6 Optional AI Enrichment

Optional pipeline:

```text
media file
   -> extract audio
   -> faster-whisper transcription
   -> split transcript
   -> local LLM classification
   -> create embeddings
   -> store in Qdrant
   -> index in Meilisearch
```

LLM classification should return:

```json
{
  "program_title_guess": "Nieuws",
  "program_type": "news",
  "topics": ["politics", "weather"],
  "people": [],
  "language": "nl",
  "country": "NL",
  "summary": "Dutch news bulletin.",
  "confidence": 0.86
}
```

AI must be optional. The app must work without external AI.

---

## 20. Channel Selection UI

The UI must be a first-class part of the app.

Main screens:

```text
1. Desired Channels
2. Channel Grid
3. Category Sidebar
4. Channel Detail Drawer
5. EPG Timeline
6. Source Manager
7. Live Discovery Status
8. Channel Plan Editor
9. Recording Dashboard
10. Import Queue
11. Media Library
12. Search
13. Settings
```

Channel grid card:

```text
[logo] [LIVE]
Channel name
Current program
Next program
Source health
[Watch] [Record] [Menu]
```

Additional UI requirements:

- responsive,
- dark mode,
- Dutch and English support,
- accessible,
- PWA-compatible,
- WebSocket status updates,
- hls.js playback for live streams,
- optimistic record button state,
- source health badges,
- discovery progress indicator,
- plan editor per channel,
- dry-run preview.

Recommended UI stack:

```text
Next.js 14 or React 18 + Vite
TypeScript
Tailwind CSS
shadcn/ui
TanStack Query
Zustand
hls.js
```

If the existing `jelly-leon-web` project uses a different frontend stack, match that stack instead.

---

## 21. Jellyfin Integration

Jellyfin integration is a core requirement.

### 21.1 Recorded Media Publication

Leon TV writes media and metadata into a local folder.

Jellyfin library configuration:

```text
Library type: TV Shows
Path: /volumes/leon-tv/media/recordings
Metadata: local NFO first, online metadata optional
```

Leon TV outputs:

```text
media file
metadata.nfo
poster.jpg
fanart.jpg
transcript.txt optional
```

This is the safest and most reliable default.

### 21.2 Live Channel Publication

Expose local HLS endpoints:

```text
/live/{channel}/index.m3u8
/timeshift/{channel}/index.m3u8
```

Jelly Leon clients can consume these endpoints directly.

### 21.3 Channel Plan Publication

The app should expose a channel plan that Jelly Leon can display.

Example endpoint:

```text
GET /api/v1/jellyfin/channels
```

Response:

```json
{
  "channels": [
    {
      "id": "npo1",
      "name": "NPO 1",
      "logo": "/media/logos/npo1.png",
      "live": true,
      "current_program": "Nieuws",
      "next_program": "Nachtjournal",
      "live_url": "/live/npo1/index.m3u8",
      "plan": {
        "mode": "record_all",
        "retention_days": 7,
        "quality": "original"
      }
    }
  ]
}
```

Example EPG endpoint:

```text
GET /api/v1/jellyfin/epg?channel=npo1&date=2026-06-15
```

### 21.4 Optional Native Jellyfin Plugin

If needed, build an optional C#/.NET Jellyfin plugin.

Plugin responsibilities:

```text
- list Leon TV channels as tuner channels
- provide EPG
- resolve live stream URLs
- resolve recorded media sources
- start/stop recordings
- expose source health
```

Use this only after the file bridge and live HLS bridge are working.

### 21.5 Watched State Sync

When possible, sync watched state back to Leon TV:

```text
media watched
partially watched
resume position
```

This allows Jellyfin playback to affect retention and recommendations.

---

## 22. Project Group Integrations

The app must expose clean integration hooks for the following projects:

```text
ai-server-manager
home-control-hub
appstore-en-fork
jelly-leon-platform
jelly-leon
jelly-leon-web
jelly-leon-clients
zoeken-en-personal-ai
media-guard-ultimate
media-source-optimizer
my_house
```

### 22.1 ai-server-manager

Use for:

- local model endpoints,
- GPU scheduling,
- transcription models,
- embedding models,
- LLM classification endpoints.

### 22.2 home-control-hub

Use for:

- start recording when TV is active,
- stop recording from home automation,
- show current channel in home dashboard,
- trigger media playback in rooms.

Example endpoints:

```text
POST /api/v1/home/commands/start-recording
POST /api/v1/home/commands/stop-recording
GET  /api/v1/home/state
```

### 22.3 appstore-en-fork

Use for:

- TrueNAS app packaging,
- update distribution,
- app metadata,
- screenshots,
- configuration examples.

### 22.4 jelly-leon-platform

Use for:

- registering Leon TV as a media source,
- exposing API metadata,
- plugin discovery,
- cross-service search.

### 22.5 jelly-leon

Use for:

- consuming media,
- client playback,
- metadata consumption,
- TV library integration.

### 22.6 jelly-leon-web

Use for:

- embedded channel widget,
- live TV panel,
- recording dashboard,
- source health widget.

### 22.7 jelly-leon-clients

Use for:

- mobile/tablet/TV channel selection,
- live playback,
- recording controls,
- media search.

### 22.8 zoeken-en-personal-ai

Use for:

- semantic search,
- transcript search,
- recommendations,
- personal AI queries.

Example queries:

```text
Find the news program from yesterday.
Search all recordings for mentions of a person.
Show me all episodes similar to what I watched last week.
```

### 22.9 media-guard-ultimate

Use for:

- local-only enforcement,
- retention policies,
- rights risk flags,
- access control,
- audit logging.

Example guard fields:

```json
{
  "source_type": "torrent",
  "rights_risk": "high",
  "distribution": "local_only",
  "retention_days": 90
}
```

### 22.10 media-source-optimizer

Use for:

- selecting best source,
- scoring sources,
- failover decisions,
- quality selection,
- latency and reliability balancing.

Score formula:

```text
score =
  0.30 * availability
+ 0.20 * quality
+ 0.15 * reliability
+ 0.10 * latency
+ 0.10 * bandwidth_efficiency
+ 0.10 * metadata_completeness
- 0.05 * legal_risk_penalty
```

### 22.11 my_house

Use for:

- room TV state,
- active channel per room,
- device mapping,
- home dashboard state.

Example state:

```json
{
  "room": "living_room",
  "device": "tv",
  "active": true,
  "channel": "NPO 1",
  "program": "Nieuws",
  "recording": true
}
```

---

## 23. Complete Tech Stack

Use the following stack unless a stronger constraint exists.

### 23.1 Core Stack

| Layer | Technology | Notes |
|---|---|---|
| Host | TrueNAS SCALE | Docker-based app host |
| Containers | Docker Engine + Docker Compose | Service packaging |
| Reverse proxy | Caddy or Traefik | TLS and routing |
| Backend | Python 3.12 | Main API and workers |
| API framework | FastAPI | Async REST and WebSocket |
| Validation | Pydantic v2 | API and model validation |
| ORM | SQLAlchemy 2.0 | Database access |
| Migrations | Alembic | Schema migrations |
| Task queue | Celery or RQ | Background jobs |
| Cache/event bus | Redis 7 | Cache, queue, events |
| Database | PostgreSQL 16 | Core metadata |
| Vector search | Qdrant | Semantic search |
| Full-text search | Meilisearch | Fast search |
| Media processing | FFmpeg | Recording, transcode, thumbnails |
| USenet | SABnzbd | NZB download |
| USenet search | NZBHydra2 optional | User-configured only |
| Torrent | qBittorrent | Torrent download |
| EPG | XMLTV + optional EPG Collector | User-provided only |
| Metadata | TMDB/TheTVDB optional | Optional enrichment |
| Transcription | faster-whisper optional | Local AI |
| LLM | Ollama optional | Local AI |
| Embeddings | bge-m3 or multilingual MiniLM optional | Local AI |
| Frontend | Next.js 14 or React 18 + Vite | Web UI |
| Frontend language | TypeScript | Type safety |
| Styling | Tailwind CSS | UI styling |
| Components | shadcn/ui | Accessible components |
| Data fetching | TanStack Query | Server state |
| Client state | Zustand | UI state |
| Video playback | hls.js + video.js | Live playback |
| Media server | Jellyfin 10.9+ | Local playback |
| Optional Jellyfin plugin | C# / .NET 8 | Native tuner integration |
| Monitoring | Prometheus + Grafana | Metrics |
| Logs | Loki or Docker logs | Log aggregation |
| Auth | Authelia or Keycloak | OIDC |
| CI/CD | GitHub Actions | Build, test, release |
| Testing | pytest, Playwright, Testcontainers | Unit and e2e tests |
| Security scanning | Trivy, Snyk, or Semgrep | Dependency scanning |
| Packaging | TrueNAS SCALE app | App distribution |

### 23.2 Docker Services

Minimum services:

```text
leon-tv-web
leon-tv-api
leon-tv-worker
postgres
redis
qdrant
meilisearch
sabnzbd
qbittorrent
proxy
```

Optional services:

```text
ollama
jellyfin
tvheadend
epg-collector
nzbhydra2
home-control-hub
zoeken-en-personal-ai
```

### 23.3 Example Docker Compose Skeleton

```yaml
services:
  leon-tv-web:
    image: lvos04/leon-tv-web:latest
    depends_on:
      - leon-tv-api

  leon-tv-api:
    image: lvos04/leon-tv-api:latest
    depends_on:
      - postgres
      - redis
      - qdrant
      - meilisearch

  leon-tv-worker:
    image: lvos04/leon-tv-worker:latest
    depends_on:
      - postgres
      - redis
      - sabnzbd
      - qbittorrent

  postgres:
    image: postgres:16
    environment:
      POSTGRES_DB: leon_tv
      POSTGRES_USER: leon_tv
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD}
    volumes:
      - leon_tv_pg:/var/lib/postgresql/data

  redis:
    image: redis:7
    volumes:
      - leon_tv_redis:/data

  qdrant:
    image: qdrant/qdrant:latest
    volumes:
      - leon_tv_qdrant:/qdrant/storage

  meilisearch:
    image: getmeili/meilisearch:1.8
    environment:
      MEILI_NO_ANALYTICS: "true"
    volumes:
      - leon_tv_meili:/meili_data

  sabnzbd:
    image: lscr.io/linuxserver/sabnzbd:latest
    environment:
      TZ: Europe/Amsterdam
    volumes:
      - leon_tv_sabnzbd_config:/config
      - leon_tv_downloads_sabnzbd:/data

  qbittorrent:
    image: lscr.io/linuxserver/qbittorrent:latest
    environment:
      TZ: Europe/Amsterdam
    volumes:
      - leon_tv_qbit_config:/config
      - leon_tv_downloads_qbit:/data

  proxy:
    image: caddy:2
    volumes:
      - ./Caddyfile:/etc/caddy/Caddyfile:ro

volumes:
  leon_tv_pg:
  leon_tv_redis:
  leon_tv_qdrant:
  leon_tv_meili:
  leon_tv_sabnzbd_config:
  leon_tv_downloads_sabnzbd:
  leon_tv_qbit_config:
  leon_tv_downloads_qbit:
```

---

## 24. TrueNAS App Packaging

App identity:

```text
name: Leon TV Source Architect
slug: leon-tv-source-architect
namespace: lvos04
description: Personal local TV acquisition, channel resolver, live source discovery, and Jellyfin bridge for TrueNAS.
```

Categories:

```text
media
dvr
jellyfin
automation
personal-server
```

Ports:

```text
web: 3000
api: 8000
sabnzbd: 8080
qbittorrent: 8080
meilisearch: 7700
qdrant: 6333
postgres: 5432
redis: 6379
```

By default, only the proxied web UI should be reachable.

TrueNAS storage mounts:

```text
/config
/media
/downloads
/logs
```

Suggested datasets:

```text
tank/leon-tv/config
tank/leon-tv/media
tank/leon-tv/downloads
tank/leon-tv/logs
```

ZFS recommendations:

```text
compression=lz4
atime=off
xattr=sa
periodic snapshots
no dedup unless required
```

---

## 25. Security Requirements

Default security posture:

```text
LAN-only
no public endpoints
no telemetry
local auth
encrypted credentials
signed media URLs
RBAC ready
audit logging
```

Authentication:

```text
Authelia or Keycloak preferred
local API tokens allowed for simple setups
Argon2id for passwords
```

Authorization roles:

```text
viewer
recorder
admin
```

Permissions:

```text
view channels
start recording
manage sources
manage channel plans
manage retention
manage users
manage Jellyfin sync
```

Media access:

```text
Do not expose raw media paths directly.
Use signed URLs with short expiration.
```

Example:

```text
GET /api/v1/media/{id}/stream?token=...
```

Encryption:

```text
TLS at reverse proxy
encrypted credentials at rest
encrypted database secrets
optional TrueNAS-level encryption
```

---

## 26. Monitoring and Operations

Collect metrics for:

```text
channel resolution success rate
live source discovery success rate
source health
stream latency
stream bitrate
disk usage
queue depth
worker failures
transcription duration
API latency
Jellyfin sync status
```

Example metrics:

```text
leon_tv_channel_resolved_total
leon_tv_live_candidate_probed_total
leon_tv_source_resolved_total
leon_tv_recording_started_total
leon_tv_recording_completed_total
leon_tv_recording_failed_total
leon_tv_source_health
leon_tv_capture_duration_seconds
leon_tv_import_job_duration_seconds
leon_tv_media_created_total
leon_tv_storage_used_bytes
```

Grafana dashboards:

```text
Channel Resolution
Live Source Health
Recording Pipeline
Storage Usage
AI Processing
Jellyfin Sync
System Overview
```

Alert conditions:

```text
channel unresolved
source down
repeated recording failures
disk usage above threshold
worker queue backlog
database errors
Jellyfin sync failure
```

---

## 27. Testing Strategy

### 27.1 Unit Tests

Test:

```text
channel name normalization
desired channel resolution
title matching
source scoring
live candidate scoring
retention policies
FFmpeg command builders
EPG parser
NFO writer
metadata matcher
channel plan generation
```

### 27.2 Integration Tests

Use Testcontainers or local fixtures for:

```text
PostgreSQL
Redis
SABnzbd API
qBittorrent API
FFprobe
FFmpeg
```

### 27.3 End-to-End Tests

Playwright scenarios:

```text
1. Load UI.
2. Submit desired channels.
3. Run auto start.
4. Live sources are discovered.
5. Source is selected.
6. Channel plan is created.
7. Recording starts.
8. Media file appears.
9. Metadata appears.
10. Jellyfin publish event is emitted.
```

### 27.4 Media Tests

Use synthetic media:

```text
10-second HLS stream
10-second MP4
sample NZB with dummy files
sample torrent
sample XMLTV file
sample M3U list
```

Check:

```text
ffprobe metadata
thumbnail generation
NFO generation
search indexing
Jellyfin scan compatibility
```

### 27.5 Security Tests

Check:

```text
unauthenticated access blocked
signed URL expiration
path traversal blocked
API rate limiting
dependency vulnerabilities
container vulnerabilities
```

---

## 28. Implementation Roadmap

Build in phases. Do not skip Phase 0.

### Phase 0: Foundation

Deliver:

```text
- monorepo
- Docker Compose
- FastAPI skeleton
- PostgreSQL + Alembic
- Redis
- Caddy reverse proxy
- basic auth
- logging
- CI/CD
- TrueNAS app skeleton
```

Definition of done:

```text
An empty Leon TV API and UI shell runs on TrueNAS.
```

### Phase 1: Channel Registry and Channel UI

Deliver:

```text
- channel data model
- channel CRUD API
- Dutch channel seed loader
- channel grid UI
- categories
- favorites
- search
- channel detail drawer
- basic EPG display
```

Definition of done:

```text
The user can select Dutch channels in a polished UI.
```

### Phase 2: Desired Channels and Auto Start

Deliver:

```text
- desired channel model
- channel request API
- natural language channel resolver
- auto start endpoint
- onboarding flow
- dry-run mode
```

Definition of done:

```text
The user can state desired channels and the app can resolve them into internal channel requests.
```

### Phase 3: Live Source Discovery

Deliver:

```text
- live source provider model
- M3U/IPTV provider
- local tuner provider
- custom HTTP search provider
- stream probe worker
- candidate scoring
- source binding
- source health
- source failover
- source retirement
```

Definition of done:

```text
The app can automatically find and select live sources for requested channels from user-configured providers.
```

### Phase 4: Source Manager and Manual Sources

Deliver:

```text
- source data model
- source CRUD API
- HLS/HTTP-TS test endpoint
- source health monitor
- source scoring
- source manager UI
- failover logic
```

Definition of done:

```text
The user can manually add stream sources and see their health.
```

### Phase 5: Channel Planner

Deliver:

```text
- channel plan model
- plan modes
- EPG-based job generation
- quality profiles
- retention policies
- plan refresh
- plan editor UI
```

Definition of done:

```text
The app can create and maintain per-channel recording plans automatically.
```

### Phase 6: Live Capture Engine

Deliver:

```text
- recording job model
- FFmpeg worker
- schedule recorder
- temporary segment storage
- finalization pipeline
- thumbnail generation
- failure handling
- recording UI
```

Definition of done:

```text
The user can record live TV from a user-provided or auto-resolved stream source.
```

### Phase 7: USenet and Torrent Import

Deliver:

```text
- SABnzbd integration
- qBittorrent integration
- import job model
- file scanner
- media detector
- post-processing
- import queue UI
```

Definition of done:

```text
The user can import NZB and torrent downloads.
```

### Phase 8: EPG and Metadata

Deliver:

```text
- XMLTV parser
- EPG importer
- EPG gap detection
- program matching
- show registry
- NFO writer
- image writer
- manual correction UI
```

Definition of done:

```text
Recordings and imports have correct program metadata.
```

### Phase 9: Search and AI

Deliver:

```text
- Meilisearch integration
- Qdrant integration
- optional Whisper transcription
- optional LLM classification
- embeddings
- transcript search
- personal AI hooks
```

Definition of done:

```text
The user can search recordings by title, date, show, topic, and transcript.
```

### Phase 10: Jellyfin Publisher

Deliver:

```text
- media folder layout
- NFO/images
- Jellyfin scanner trigger
- live HLS endpoints
- channel plan endpoints
- EPG endpoints
- optional Jellyfin tuner plugin
- Jelly Leon client integration
```

Definition of done:

```text
Recorded and live TV are available in Jellyfin / Jelly Leon.
```

### Phase 11: Project Integration

Deliver:

```text
- home-control-hub webhooks
- media-source-optimizer API
- media-guard-ultimate policies
- zoeken-en-personal-ai search hooks
- my_house state
- appstore-en-fork packaging
- ai-server-manager model endpoints
```

Definition of done:

```text
Leon TV behaves like a native part of the project group.
```

### Phase 12: Advanced Improvements

Deliver optional advanced features:

```text
- source memory and learning
- dual-source recording
- channel fingerprinting
- auto-catchup fallback
- storage budget enforcement
- bandwidth-aware scheduling
- low-latency live mode
- commercial break handling
- personalized recommendations
- source decay automation
- channel profiles
- Jellyfin channel groups
- watched state sync
```

Definition of done:

```text
The system improves reliability, usability, and storage efficiency over time.
```

### Phase 13: Packaging and Hardening

Deliver:

```text
- TrueNAS app definition
- update flow
- backup/restore
- retention automation
- security hardening
- monitoring
- documentation
- e2e tests
```

Definition of done:

```text
The app is installable and operationally stable on TrueNAS.
```

---

## 29. Recommended Repository Layout

```text
leon-tv-source-architect/
  apps/
    api/
      app/
        main.py
        core/
        models/
        api/
        services/
        workers/
        metadata/
        tests/
      pyproject.toml
      Dockerfile
      alembic/
    worker/
      worker/
      pyproject.toml
      Dockerfile
    web/
      src/
        app/
        components/
        lib/
        styles/
      next.config.ts
      package.json
      Dockerfile
  jellyfin-plugin/
    src/
    LeonTv.SourceArchitect.csproj
    tests/
  packaging/
    truenas/
      app.yaml
      Caddyfile
      docker-compose.yml
    docker/
    appstore/
  docs/
    architecture.md
    api.md
    deployment.md
    integration.md
  prompts/
    claude-code/
      00-master-context.md
      01-foundation.md
      02-channel-registry.md
      03-desired-channels.md
      04-live-discovery.md
      05-channel-planner.md
      06-hls-recorder.md
      07-usenet-import.md
      08-torrent-import.md
      09-epg-metadata.md
      10-jellyfin-publisher.md
  data/
    examples/
      channels.example.json
      sources.example.json
      live-source-providers.example.yaml
      channel-plans.example.json
      retention.example.json
```

---

## 30. Example User Data Layout

User-specific data must be kept outside the code repository.

```text
/volumes/leon-tv/config/
  channels.json
  sources.json
  live-source-providers.yaml
  channel-plans.json
  retention.json
  epg/
  import/
    nzb/
    torrents/
    files/
  credentials/
```

Example `channels.json`:

```json
{
  "channels": [
    {
      "id": "npo1",
      "slug": "npo1",
      "name": "NPO 1",
      "country": "NL",
      "epg_id": "npo1",
      "category": "public",
      "language": "nl",
      "favorite": true,
      "active": true
    },
    {
      "id": "rtl4",
      "slug": "rtl4",
      "name": "RTL 4",
      "country": "NL",
      "epg_id": "rtl4",
      "category": "commercial",
      "language": "nl",
      "favorite": true,
      "active": true
    }
  ]
}
```

Example `live-source-providers.yaml`:

```yaml
live_source_providers:
  - name: nl-iptv-list-1
    type: m3u_list
    url: "/config/sources/nl-channels.m3u"

  - name: local-satip
    type: satip_scan
    host: "192.168.1.50"
    port: 8999
```

Example `channel-plans.json`:

```json
{
  "plans": [
    {
      "channel_id": "npo1",
      "mode": "record_all",
      "quality_profile": "original",
      "retention_days": 7,
      "jellyfin_publish": true
    },
    {
      "channel_id": "rtl4",
      "mode": "record_current",
      "catchup_minutes": 60,
      "quality_profile": "1080p",
      "jellyfin_publish": true
    }
  ]
}
```

Do not commit real user source endpoints to the repository.

---

## 31. Example Full Automatic Flow

User starts app and says:

```text
I want NPO 1, NPO 2, RTL 4 and SBS6. Record everything and add it to Jellyfin.
```

App behavior:

```text
1. Resolve requested channel names to internal channels.
2. Create channel requests.
3. Search configured live source providers.
4. Find candidate streams for each channel.
5. Probe candidates.
6. Select best source per channel.
7. Create a record_all plan for each channel.
8. Generate recording jobs from EPG.
9. Start live recording for currently airing programs.
10. Write completed recordings to local media.
11. Attach EPG metadata.
12. Publish live HLS endpoints.
13. Publish channels and EPG to Jellyfin / Jelly Leon.
14. Add completed recordings to the Jellyfin TV library.
```

---

## 32. Example Auto Start Request

```json
{
  "channels": ["NPO 1", "NPO 2", "RTL 4", "SBS6"],
  "plan_mode": "record_all",
  "quality_profile": "original",
  "retention_days": 7,
  "publish_to_jellyfin": true,
  "dry_run": false
}
```

Example response:

```json
{
  "status": "started",
  "resolved_channels": [
    "npo1",
    "npo2",
    "rtl4",
    "sbs6"
  ],
  "source_resolution": [
    {
      "channel_id": "npo1",
      "source_id": "src-hls-npo1-a",
      "score": 0.93
    },
    {
      "channel_id": "rtl4",
      "source_id": "src-http-rtl4-a",
      "score": 0.88
    }
  ],
  "plans_created": 4,
  "recordings_started": 4,
  "jellyfin_publish": true
}
```

---

## 33. Example Jellyfin Channel Publication

```json
{
  "channels": [
    {
      "id": "npo1",
      "name": "NPO 1",
      "logo": "/media/logos/npo1.png",
      "live": true,
      "current_program": "Nieuws",
      "next_program": "Nachtjournal",
      "live_url": "/live/npo1/index.m3u8",
      "plan": {
        "mode": "record_all",
        "retention_days": 7,
        "quality": "original"
      }
    }
  ]
}
```

---

## 34. Advanced Improvements

The following improvements should be included in the plan. Some can be implemented after the core MVP is stable.

### 34.1 Source Memory / Learning

The app should remember which sources work well.

For every source, track:

```text
success rate
failure count
average bitrate
average latency
stream drop count
resolution changes
codec changes
time of day performance
```

Then the source scorer can prefer stable sources.

Example:

```text
Source A has worked 92% of the time.
Source B has worked 61% of the time.
Prefer Source A.
```

This makes automatic channel resolution much better over time.

### 34.2 Dual-Source Recording

For important channels, record from two sources when possible.

Example:

```text
NPO 1:
  primary: HLS stream A
  fallback: SAT>IP stream B
```

This improves reliability.

The app can keep the highest-quality copy and delete the lower-quality duplicate.

### 34.3 Channel Fingerprinting

Sometimes a stream has no good metadata.

Add optional channel fingerprinting:

```text
audio fingerprint
logo detection
frame hash
channel name in on-screen graphics
EPG timing match
```

This helps the app confirm:

```text
This stream is really NPO 1.
```

Useful for:

- bad M3U labels,
- renamed streams,
- local tuners,
- uncertain IPTV lists.

### 34.4 EPG Gap Filling

Live TV planning depends heavily on EPG.

Add an EPG quality layer:

```text
- missing program
- wrong duration
- duplicate title
- unknown show
- wrong channel mapping
```

The app can:

- flag low-confidence EPG items,
- use AI to classify unknown programs,
- let the user correct once,
- remember the correction.

This improves automatic recording accuracy.

### 34.5 Auto-Catchup Fallback

If live recording fails, the app can automatically backfill later.

Flow:

```text
live source fails
        ↓
mark program missed
        ↓
search USenet/torrents for that program
        ↓
download later
        ↓
import into Jellyfin
```

This is very useful for Dutch TV because many programs become available as rips shortly after broadcast.

### 34.6 Storage Budget per Channel

Automatic recording can fill disks quickly.

Add storage budgets:

```json
{
  "channel_id": "npo1",
  "max_daily_gb": 50,
  "retention_days": 7,
  "quality_profile": "1080p"
}
```

The scheduler should estimate storage before recording:

```text
bitrate × duration × number of channels
```

Then it can avoid disk overflow.

### 34.7 Bandwidth-Aware Scheduling

If the user has limited internet speed, the app should not run heavy searches and downloads at the same time as live recording.

Add:

```text
max_live_bandwidth_mbps
max_download_bandwidth_mbps
schedule_downloads_after: 23:00
pause_downloads_when_live_recording_active
```

This makes the system better for home networks.

### 34.8 Low-Latency Live Mode

For live TV, standard HLS can have 10-30 seconds delay.

Add optional low-latency mode:

```text
LL-HLS
CMAF
HTTP-TS direct
WebSocket stream
local capture
```

Not all sources support this, but the app should detect and prefer low-latency sources when the user wants live viewing.

### 34.9 Commercial Break Handling

For recorded TV, add optional break detection.

It can:

- detect long audio silence,
- detect scene changes,
- use EPG boundaries,
- mark commercial segments,
- optionally skip or trim them later.

This is optional, but very useful for a personal TV archive.

### 34.10 Personalized Recommendations

Connect with `zoeken-en-personal-ai` to learn:

```text
which shows the user watches
which channels matter most
which recordings get watched
which recordings are ignored
```

Then the app can improve plans automatically.

Example:

```text
User rarely watches NPO 3 movies.
Keep only NPO 3 news and documentaries.
```

### 34.11 Dry-Run Mode

Very important before automatic recording starts.

The user can ask:

```text
What would you record if I enable NPO 1, RTL 4 and SBS6 for one week?
```

Output:

```text
channels: 3
estimated recordings: 186
estimated storage: 1.2 TB
estimated bandwidth: 40 GB/day
highest risk sources: 2
Jellyfin sync: enabled
```

This builds trust and prevents bad automatic behavior.

### 34.12 Source Decay and Automatic Retirement

Live streams die.

The app should automatically retire bad sources:

```text
no signal for 24h
codec broken
wrong channel content
too many failures
provider marked offline
```

Then it can search for a replacement.

This is essential for automatic live channel discovery.

### 34.13 Channel Profiles

Allow groups of channels.

Examples:

```text
Dutch Main
News Only
Sports
Kids
Background TV
```

Each profile can have its own plan.

Example:

```json
{
  "profile": "news",
  "channels": ["NPO Nieuws", "RTL Nieuws", "SBS Nieuws"],
  "mode": "record_all",
  "retention_days": 3
}
```

This makes the app much easier to use.

### 34.14 Jellyfin Channel Groups

In Jellyfin / Jelly Leon, publish channels as groups:

```text
Dutch TV
News
Sports
Kids
Auto Record
```

This makes the Jellyfin side cleaner.

### 34.15 Watched State and Retention

If a recording is watched in Jellyfin, the app can keep it longer.

If a recording is never watched, the app can delete it earlier.

Example:

```text
watched within 3 days:
  keep 30 days

never watched:
  delete after 7 days
```

This improves storage usage.

---

## 35. Claude Code Behavior Rules

When implementing this project, follow these rules:

1. Read this plan before coding.
2. Preserve the policy-safe constraints.
3. Do not add default external endpoints.
4. Do not add default indexer URLs.
5. Do not add default tracker URLs.
6. Do not add paywall scraping by default.
7. Do not add DRM bypass by default.
8. Do not expose media publicly by default.
9. Keep source configuration user-controlled.
10. Use example domains in tests.
11. Use synthetic media fixtures in tests.
12. Keep the app modular.
13. Prefer a working local MVP over optional features.
14. Implement Jellyfin file bridge before optional native Jellyfin plugin.
15. Implement live source discovery before advanced automatic backfill.
16. Implement channel plans before complex scheduling.
17. Keep Dutch channel metadata as factual seed data only.
18. Keep legal responsibility with the user-configured sources.
19. If a task seems sensitive, implement the neutral connector and leave the sensitive data in user configuration.
20. Do not let legal disclaimers block local functionality.
21. Do not turn the app into a public service.

---

## 36. Acceptance Criteria

The system is acceptable when:

1. A user can start the app.
2. A user can state desired channels.
3. The app resolves requested channel names to internal channels.
4. The app searches configured live source providers.
5. The app probes candidate streams.
6. The app selects the best source per channel.
7. The app creates a per-channel plan.
8. The app generates recording jobs from EPG and the plan.
9. The app records live TV from a resolved source.
10. The app writes completed recordings to local media.
11. The app attaches EPG and show metadata.
12. The app writes Jellyfin-compatible NFO and image files.
13. The app exposes local live HLS endpoints.
14. The app publishes channel plans to Jellyfin / Jelly Leon.
15. The user can import NZB and torrent downloads.
16. The user can search recordings by title, date, show, topic, and transcript.
17. The app passes unit, integration, and e2e tests.
18. The app contains no default infringing source endpoints.
19. The app does not bypass DRM by default.
20. The app does not expose media publicly by default.

---

## 37. Definition of Done

The project is done when:

1. The app installs on TrueNAS as a local app.
2. The UI lets the user request Dutch channels.
3. The app automatically resolves requested channels.
4. The app automatically searches user-provided live source providers.
5. The app probes, scores, and selects live sources.
6. The app creates per-channel recording plans.
7. The app records live TV automatically according to those plans.
8. The app can import NZB/torrent/local file media.
9. The app attaches EPG and show metadata.
10. The app writes Jellyfin-compatible metadata.
11. The app exposes local live HLS endpoints.
12. The app publishes channels, EPG, plans, and recordings to Jellyfin / Jelly Leon.
13. The app integrates with the listed project group services.
14. The app passes unit, integration, and e2e tests.
15. The app contains no default external source endpoints.
16. The app does not bypass DRM by default.
17. The app does not expose media publicly by default.
18. The app is documented for local deployment.
