# UpdateGuard — Architecture

UpdateGuard is an **update intelligence and risk advisor**. It does not install anything.
It answers one question per pending update: *should this machine install it now?*

```
┌──────────────────────────── Desktop (Tauri 2) ─────────────────────────────┐
│  React + TS + Tailwind UI  ──invoke──▶  Rust command layer                  │
│                                         ├─ ug-sysprobe (read-only scan)     │
│                                         ├─ local store (SQLite, app data)   │
│                                         ├─ backend client (reqwest, logged) │
│                                         └─ background sync + notifications  │
└───────────────────────────────┬────────────────────────────────────────────┘
                                │ HTTPS/HTTP, minimal matching profile only
┌───────────────────────────────▼──────────────── Backend (FastAPI) ─────────┐
│ API v1 ─▶ Pipeline: discovery ─▶ community collection ─▶ NLP processing     │
│                     ─▶ dedup/clustering ─▶ compatibility ─▶ risk/confidence │
│                     ─▶ recommendation + explanation ─▶ history/notification │
│ Scheduler (asyncio) runs collectors on configurable intervals               │
│ PostgreSQL (SQLite for tests/dev) via SQLAlchemy 2 + Alembic                │
└────────────────────────────────────────────────────────────────────────────┘
```

## 1. Components

### 1.1 `crates/sysprobe` — native system detection (Rust)

A standalone library + CLI (`sysprobe --json`). It is used by the Tauri app and can be
built and tested without any GUI toolkit.

* **Read-only by construction.** It reads `/sys`, `/proc`, `/etc/os-release`, and runs
  read-only commands (`lspci`, `lsusb`, `modinfo`, `dkms status`, `rpm -q`,
  `dpkg-query`, `fwupdmgr get-devices --json`, PowerShell CIM queries) with timeouts.
  It never writes system state and never asks for elevation.
* **Graceful degradation.** Every probe returns `Option`/empty collections and appends a
  `ScanWarning { probe, message }` when a tool or permission is missing.
* **Privacy.** No hostname, username, serial numbers, MAC addresses, or file contents are
  collected.
* **Pure parsers.** All parsing is in pure functions (`parse_os_release`, `parse_lspci_mm`,
  `parse_windows_cim_json`, …) so Windows detection is unit-tested on Linux CI using
  recorded fixtures, and vice versa.
* A `CommandRunner` trait abstracts process execution for tests.

### 1.2 `apps/desktop` — Tauri 2 shell

* `src-tauri/src/store.rs` — SQLite (rusqlite, bundled) in the OS app-data directory:
  scans, settings, user marks (installed / issue encountered / resolved), assessment
  snapshots (local risk history), notification ledger, network activity log.
* `src-tauri/src/backend.rs` — the only network client. Every request is logged locally
  (method, URL, purpose, bytes) and shown in *Settings → Network activity*.
* `src-tauri/src/sync.rs` — background loop: rescan on schedule, sync the minimal
  profile, fetch assessments, diff against previous snapshots, emit notifications.
* Frontend talks only to Rust via `invoke`; it holds no secrets and makes no HTTP calls.

### 1.3 `backend` — intelligence service (Python / FastAPI)

| Package | Responsibility |
|---|---|
| `app/core` | settings (pydantic-settings, env), logging, device-token auth |
| `app/db` | SQLAlchemy models, session, Alembic migrations |
| `app/services/versioning.py` | rpmvercmp-style version comparison, range checks, NVIDIA/Windows build normalisation |
| `app/services/http.py` | shared HTTP client: identifying UA, per-host rate limiting, retries, timeouts |
| `app/services/discovery/*` | official update source adapters |
| `app/services/community/*` | community report collectors |
| `app/services/nlp/*` | structured extraction (rules + optional LLM), embeddings, dedup, clustering |
| `app/services/compatibility.py` | match reports/issues against the device |
| `app/services/risk/*` | configurable risk + confidence scoring, recommendation, explanation |
| `app/services/resolution.py` | official resolution tracking (bug tracker states, release notes) |
| `app/services/pipeline.py` | orchestrates a device assessment end-to-end |
| `app/services/scheduler.py` | periodic collection jobs |
| `app/api/v1/*` | REST endpoints |

## 2. Data flow for one device

1. Desktop scans → `SystemProfile` (full, stays local).
2. Desktop derives a **matching profile** (vendor/device IDs, model names, versions, OS,
   kernel, laptop vendor/model) and `PUT /api/v1/devices/{id}/profile`.
3. `POST /api/v1/devices/{id}/discover` → for each component the *adapter registry* picks
   applicable adapters (e.g. NVIDIA GPU on Linux → `nvidia_linux`; Fedora → `fedora_bodhi`
   for `kernel` and `linux-firmware`; Windows 11 24H2 x64 → `msrc_cvrf`). Adapters return
   `UpdateCandidate`s which are upserted as `UpdateRelease` rows and linked to the device
   as `DeviceUpdate` (current vs target version).
4. For each pending update the **query builder** produces search terms from component
   identity + versions (e.g. `mt7921 7.3`, `RTX 2050 620.73`) and runs every applicable
   collector. Results are cached per query with a TTL so many devices share collection.
5. **Processing**: extraction → canonical URL / content-hash dedup → semantic clustering
   into `Issue`s → independence counting (distinct hashed authors across platforms).
6. **Compatibility**: each issue is matched against the device: `exact_device`,
   `exact_component`, `hardware_family`, `similar_hardware`, `os_specific`,
   `kernel_specific`, `unknown`, `not_applicable`, plus a version match quality.
7. **Scoring**: four risk factors and seven confidence factors (Section 3) → risk band →
   recommendation (`INSTALL` / `POSTPONE` / `AVOID` / `INSUFFICIENT_DATA`) with a
   structured explanation and the exact evidence rows used (`AssessmentEvidence`).
8. **History**: if risk band, recommendation, or score (±5) changes vs the previous
   assessment, a `RiskHistory` row is written with machine-generated reasons (new
   reports, resolution changed, compatibility changed, evidence aged). Previous
   assessments are never overwritten.
9. **Notifications** are generated from history transitions and new releases, filtered by
   the device's `NotificationPreference`, and delivered to the desktop on sync.

## 3. Scoring model (deterministic, configurable, heuristic)

Three **independent** dimensions (see `docs/RISK_SCORING.md`, `CONFIDENCE_SCORING.md`,
`SECURITY_URGENCY.md`). Scoring version `2026.3.16`. Weights in
`backend/app/services/risk/config.py`; override risk weights with
`UG_RISK_WEIGHTS='{"community_impact":0.25,...}'`.

**Technical risk (0–100)** = weighted community_impact + issue_severity +
device_compatibility + freshness_resolution, with weak hardware matches down-scaled.
Empty failure evidence yields score 0 but `risk_level=unknown` when coverage/observation
is incomplete — never presented as “proven safe.”

**Confidence (0–100)** from independent reports, source reliability, hardware/version
match, reproducibility, official confirmation, freshness, and source coverage. Silence
is capped by observation window × community breadth.

**Security urgency (0–100)** from vulnerability severity, exploit status, applicability,
exposure, and update relevance — independent of install risk.

**Recommendation rules** (see `docs/RECOMMENDATION_POLICY.md`)

| Condition | Result |
|---|---|
| Insufficient / unavailable / stale evidence, or confidence &lt; 35 | `CONDITIONAL` |
| Avoid-qualifying severe issue + confidence ≥ 60 | `AVOID` |
| Low observed risk + confidence ≥ 55 + adequate coverage/observation | `INSTALL` |
| Serious plausible issues without AVOID qualification | `POSTPONE` |
| Mixed / incomplete otherwise | `CONDITIONAL` |

Historical assessments may still show `INSUFFICIENT_DATA`; new assessments emit `CONDITIONAL`.

## 4. Resolution tracking

`OfficialResolution` rows are append-only. Sources:
* Bugzilla status (`NEW`→unresolved, `ASSIGNED`→under_investigation,
  `MODIFIED/ON_QA`→partially_fixed, `CLOSED ERRATA|CURRENTRELEASE|NEXTRELEASE|UPSTREAM`→
  confirmed_fixed with `cf_fixed_in`).
* Launchpad task status (`Triaged/In Progress`→under_investigation,
  `Fix Committed`→partially_fixed, `Fix Released`→confirmed_fixed).
* GitHub issues in vendor-owned repositories (`closed`/`completed`→partially_fixed until
  a release containing the fix is identified, `not_planned`→unknown).
* Release notes of newer versions: an issue is marked fixed only when its signature is
  semantically matched in a "fixed" section. **Absence from release notes is never
  treated as a fix.**

Each status change triggers re-assessment of affected device updates.

## 5. Privacy & security

* Full hardware profile stays local. The backend receives only fields required for
  matching (see `apps/desktop/src-tauri/src/profile.rs::to_matching_profile`).
* "Cloud sync" toggle off ⇒ the desktop performs **no network requests at all**; it shows
  the last cached assessments, labelled with their age.
* Devices authenticate with a random bearer token issued at registration; only its
  SHA-256 hash is stored server-side.
* Community authors are stored as salted SHA-256 hashes (needed for independence
  counting), never as raw usernames.
* All third-party credentials (Reddit, GitHub, Microsoft Graph, LLM) are backend
  environment variables; the desktop never sees them.

## 6. Extensibility

* New update source: implement `UpdateSourceAdapter` (`applies_to(component, os)` +
  `discover(...)`) and register it.
* New community source: implement `CommunityCollector` (`applies_to(query)` +
  `collect(query)`) and register it.
* New hardware family: add an entry to `app/services/nlp/taxonomy.py::HARDWARE_FAMILIES`.
* New OS: add a `sysprobe` module and adapter mappings; scoring is OS-agnostic.
