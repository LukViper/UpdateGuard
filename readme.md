# UpdateGuard

UpdateGuard is a cross-platform desktop advisor for driver, kernel, firmware and OS updates. It scans your hardware, OS and drivers locally, looks up official update sources and community reports, and tells you whether each update should be **installed**, **postponed**, or **avoided**, with a risk score, a confidence score, an explanation, and links to every source it used.

Supported platforms: **Windows 10/11** and **Linux** (Fedora and Ubuntu/Debian are the priority distributions).

> **V1 is advisory only.** UpdateGuard never installs, removes, or modifies drivers, updates, kernels, firmware, BIOS, or kernel parameters. It never requires administrator privileges for ordinary scanning. Every action is performed by you, using the vendor's own tools.

---

## Contents

- [What it does](#what-it-does)
- [Privacy](#privacy)
- [Architecture](#architecture)
- [Supported hardware and sources](#supported-hardware-and-sources)
- [Repository layout](#repository-layout)
- [Prerequisites](#prerequisites)
- [Quick start on Windows](#quick-start-on-windows)
- [Download website](#download-website)
- [Running the backend](#running-the-backend)
- [Running the desktop app](#running-the-desktop-app)
- [Building the desktop app](#building-the-desktop-app)
- [Running the tests](#running-the-tests)
- [Configuration (environment variables)](#configuration-environment-variables)
- [Command-line tools](#command-line-tools)
- [Status and known limitations](#status-and-known-limitations)
- [Documentation](#documentation)

---

## What it does

- **Local hardware and OS inspection** (`crates/sysprobe`): reads CPU, GPU, storage, network, USB, firmware, OS, kernel, and installed driver and package information. It only reads; it never changes the system.
- **Update discovery**: finds candidate updates from official sources (NVIDIA, Fedora Bodhi, Ubuntu Launchpad, kernel.org, Microsoft MSRC, LVFS/fwupd, and more).
- **Community intelligence**: collects reports from Fedora Discourse, GitHub issues, Red Hat Bugzilla, Launchpad bugs, RSS news, and (with credentials) Reddit.
- **Matching**: deduplicates reports and matches them to your exact components, versions, and vendor IDs, with a match level for each report.
- **Risk and confidence scoring**: deterministic, configurable scoring from 0 to 100 for risk and confidence, with per-factor breakdowns.
- **Recommendations**: `INSTALL`, `POSTPONE`, `AVOID`, or `INSUFFICIENT DATA`, each with a plain-language explanation of why.
- **Resolution tracking**: follows whether reported problems are fixed in official releases, and keeps an append-only history of risk over time.
- **Change detection**: compares each local scan to the previous one and reports version changes. Nothing is uploaded for this.
- **Notifications**: desktop notifications for new updates and critical risks, controlled by per-user preferences.
- **Manual checks**: for hardware or vendors without an API, it lists the official page to check yourself.

## Privacy

- **Cloud analysis is off by default.** With it off, UpdateGuard makes no network requests at all.
- When you turn it on, the only data sent is the **matching profile**: component IDs, vendor IDs, and versions. The Overview screen shows the exact payload before you opt in, and lists what is never sent.
- The backend issues a device token and stores only its hash. The token is sent only in the `Authorization` header and is never logged.
- No personal files, usernames, or unrelated system information are collected.
- Community author identifiers are salted and hashed before storage (`UG_AUTHOR_HASH_SALT`).
- Local data lives in the app data directory in SQLite, with 0600 permissions on Unix. Settings and the network log are visible in the app.
- API credentials live only in the backend environment. They are never included in frontend code.

## Architecture

```
┌────────────────────────── Desktop (Tauri 2) ───────────────────────────┐
│  React + TypeScript UI  ──invoke──►  Rust shell (apps/desktop/src-tauri)│
│                                       │                                │
│                                       ├─ ug-sysprobe  (local scan)     │
│                                       └─ ug-client    (SQLite store,   │
│                                                        sync, API)      │
└───────────────────────────────────────────┬────────────────────────────┘
                                            │ HTTPS (optional, cloud analysis)
┌───────────────────────── Backend (FastAPI, /api/v1) ───────────────────┐
│ Discovery adapters ─► Community collectors ─► NLP (extraction, dedup,   │
│ (official sources)    (community reports)     similarity, clustering)   │
│                                   │                                    │
│                 Compatibility match ─► Risk & confidence ─► Recommendation
│                                   │                                    │
│          PostgreSQL / SQLite (SQLAlchemy, Alembic) ◄── JobManager, Scheduler
└────────────────────────────────────────────────────────────────────────┘
```

- **`crates/sysprobe`** (Rust): read-only hardware, OS and driver probe. Linux uses `lspci`, `lsusb`, `/proc`, `/sys` and fwupd. Windows uses CIM/WMI queries.
- **`crates/ugclient`** (Rust): GUI-free core. Local SQLite store (WAL mode), the API client (every request is logged, with the token kept out of the log), and the sync service.
- **`apps/desktop`** (Tauri 2 + React 19 + Vite + Tailwind v4): the UI. The Rust shell exposes a small set of commands, runs a background sync loop, and sends notifications.
- **`backend`** (Python, FastAPI, SQLAlchemy 2, Alembic, Pydantic): discovery, community collection, NLP, the risk engine, jobs, and the scheduler. The default database is SQLite. PostgreSQL is supported through the SQLAlchemy URL.
- **Embeddings**: Sentence Transformers (`all-MiniLM-L6-v2`) when the optional `nlp` extra is installed. Otherwise a deterministic hashing embedder is used, with lower recall for paraphrased duplicates.
- **LLM**: optional structured extraction through any OpenAI-compatible endpoint (for example Ollama). Not required. Paid AI is not needed.

The full design, the scoring model, and the resolution-tracking rules are in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## Supported hardware and sources

| Area | Linux | Windows |
|---|---|---|
| Hardware inventory | PCI and USB devices, CPU, storage, network, GPU | CIM/WMI: CPU, GPU, storage, network, USB, drivers |
| Firmware | fwupd (LVFS) | Firmware and BIOS version reported by the OS |
| OS and kernel | `/etc/os-release`, kernel version, DKMS modules, packages | Windows build and update history |
| Update discovery | NVIDIA Linux driver, Fedora Bodhi, Ubuntu Launchpad, kernel.org, LVFS/fwupd | NVIDIA Windows driver, Microsoft MSRC CVRF, Microsoft release health (needs Graph credentials) |
| Community reports | Fedora Discourse, GitHub issues, Red Hat Bugzilla, Launchpad bugs, RSS news, Reddit (needs credentials) | GitHub issues, RSS news, Reddit (needs credentials) |

Sources that need credentials are reported as `unavailable` with the reason. They do not cause failures. Each source's status is shown in the app's Settings page.

## Repository layout

```
Cargo.toml                 Rust workspace
crates/sysprobe/           Local hardware/OS/driver probe (+ sysprobe CLI)
crates/ugclient/           Local store, API client, sync service
apps/desktop/              React UI (src/) and Tauri shell (src-tauri/)
backend/                   FastAPI service, migrations, tests
website/                   Public download landing page (brand thumbnail + installers)
docs/ARCHITECTURE.md       Design document
scripts/                   Linux localdeps helpers + Windows PowerShell scripts
.github/workflows/ci.yml   Ubuntu + Windows CI (tests and installers)
render.yaml                Render static site for website/
```

## Prerequisites

Common:
- **Rust** stable toolchain with `cargo`. Install from <https://rustup.rs>.
- **Node.js** with `npm`. Use a version that Vite 7 supports (Node 20.19+ or 22.12+).
- **Python** 3.11 or newer.
- **Git**.

### Windows 10/11

- **Microsoft C++ Build Tools** (Visual Studio Build Tools with the "Desktop development with C++" workload). Required by the Rust MSVC toolchain.
- **WebView2 runtime**. It is already installed on current Windows 10/11. The NSIS/MSI installer bootstraps it if it is missing.
- **PowerShell 5.1+** (built into Windows) or PowerShell 7. Used only for read-only CIM queries.
- Use `py -3` (the Python launcher) if `python` is not on your PATH.

Check and optionally install tools:

```powershell
.\scripts\windows-setup.ps1
.\scripts\windows-setup.ps1 -Install   # uses winget when available
```

## Quick start on Windows

From a PowerShell prompt at the repository root:

```powershell
# 1. Prerequisites (once)
.\scripts\windows-setup.ps1

# 2. Dev mode: backend on :8000 + desktop app
.\scripts\windows-dev.ps1
```

In the app:
1. Click **Scan hardware** (runs locally; no admin rights).
2. Open **Settings**, keep the backend URL as `http://127.0.0.1:8000`, turn on **Cloud analysis**, review the payload, confirm.
3. Click **Sync now**.

Build installers (NSIS current-user + MSI):

```powershell
.\scripts\windows-build.ps1
```

Installers are written under `target\release\bundle\nsis\` and `target\release\bundle\msi\`. The NSIS installer uses **current-user** mode and does not require administrator rights. WebView2 is downloaded during install if needed. Builds are unsigned, so SmartScreen may warn on first run.

### Fedora

```bash
sudo dnf install gcc gcc-c++ make pkgconf-pkg-config openssl-devel \
  webkit2gtk4.1-devel gtk3-devel libsoup3-devel librsvg2-devel \
  libappindicator-gtk3-devel pciutils usbutils fwupd
```

### Ubuntu / Debian

```bash
sudo apt install build-essential pkg-config libssl-dev libwebkit2gtk-4.1-dev \
  libgtk-3-dev libsoup-3.0-dev librsvg2-dev libxdo-dev libayatana-appindicator3-dev \
  pciutils usbutils fwupd
```

`fwupd` is optional. Without it, firmware update discovery reports `unavailable`.

## Running the backend

The backend is needed only for cloud analysis. The desktop app's local scan works without it.

**Linux / macOS:**

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"           # add ".[dev,nlp]" for Sentence Transformers embeddings
python -m app.cli migrate         # create or upgrade the database
python -m app.cli serve --host 127.0.0.1 --port 8000
```

**Windows (PowerShell):**

```powershell
# Preferred: starts backend + desktop together
.\scripts\windows-dev.ps1

# Or backend only:
.\scripts\windows-dev.ps1 -BackendOnly
```

Manual equivalent:

```powershell
cd backend
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
python -m app.cli migrate
python -m app.cli serve --host 127.0.0.1 --port 8000
```

Check that it is running:

```bash
curl http://127.0.0.1:8000/health
```

On Windows PowerShell: `Invoke-RestMethod http://127.0.0.1:8000/health`

The API is served under `/api/v1`. Interactive documentation is at `http://127.0.0.1:8000/docs`.

By default `serve` listens on `0.0.0.0`. Use `--host 127.0.0.1` for a local-only server.

## Running the desktop app

**Windows:** `.\scripts\windows-dev.ps1` (or `-DesktopOnly` if the backend is already up).

**Linux / macOS** (new terminal):

```bash
cd apps/desktop
npm install
npm run tauri dev
```

On first launch the app scans the machine and stores the results in its local database. It then shows the Overview. To use cloud analysis:

1. Open **Settings**.
2. Set the backend URL (default `http://127.0.0.1:8000`).
3. Turn on **Cloud analysis**, review the payload preview, and confirm.
4. Click **Sync now**.

To use the app with no backend at all, leave cloud analysis off. You still get the local inventory, version-change history, and manual-check links.

## Building the desktop app

**Windows:**

```powershell
.\scripts\windows-build.ps1
```

**Linux / macOS:**

```bash
cd apps/desktop
npm install
npm run tauri build
```

Output is written under `target/release/bundle/`:

- **Windows:** `nsis/` (current-user, no admin) and `msi/` installers. WebView2 is bootstrapped during install if missing. Installers are unsigned.
- **Linux:** `deb/`, `rpm/`, and `appimage/`. The `.deb` and `.rpm` packages depend on `pciutils` and `usbutils`.

Build the Rust workspace on its own with `cargo build --workspace --release` from the repository root.

CI builds Ubuntu and Windows installers on every push to `main`/`master` (see `.github/workflows/ci.yml`).

### Linux without root access

If you cannot install the WebKitGTK development packages system-wide, `scripts/fetch-localdeps.sh` (Fedora only) downloads them into `.localdeps/root` without root. Then:

```bash
./scripts/fetch-localdeps.sh
source scripts/localdeps-env.sh
npm run tauri build      # from apps/desktop
```

Installing the packages system-wide, as shown in [Prerequisites](#prerequisites), is the supported route.

## Running the tests

**Backend** (107 tests, mocked external APIs, deterministic):

```bash
cd backend
pytest
ruff check .
```

**Rust** (35 tests across the workspace):

```bash
cargo test --workspace
```

The Linux and Windows probe tests use recorded fixtures (`lspci`, `lsusb`, `cpuinfo`, `os-release`, fwupd JSON, and Windows CIM JSON), so they run on any OS.

**Frontend** (type check and production build):

```bash
cd apps/desktop
npm run typecheck
npm run build
```

External services are mocked in every test. Mock data is never shown in the app as real information.

## Configuration (environment variables)

The backend reads `UG_`-prefixed environment variables, or a `.env` file in `backend/`. Every credential is optional. An integration without credentials reports `unavailable` instead of failing.

| Variable | Purpose |
|---|---|
| `UG_DATABASE_URL` | Database URL. Default `sqlite:///./updateguard.db`. PostgreSQL URLs are accepted by SQLAlchemy. |
| `UG_AUTHOR_HASH_SALT` | Salt for hashing community author IDs. **Set this in production.** |
| `UG_ADMIN_TOKEN` | Token for the manual official-resolution endpoint. Empty disables it. |
| `UG_GITHUB_TOKEN` | Raises GitHub API limits for issue collection. |
| `UG_REDDIT_CLIENT_ID`, `UG_REDDIT_CLIENT_SECRET` | Enables the Reddit collector. |
| `UG_MSGRAPH_TENANT_ID`, `UG_MSGRAPH_CLIENT_ID`, `UG_MSGRAPH_CLIENT_SECRET` | Enables Microsoft release-health discovery. |
| `UG_LLM_BASE_URL`, `UG_LLM_MODEL`, `UG_LLM_API_KEY` | Optional OpenAI-compatible endpoint for structured extraction. |
| `UG_EMBEDDING_BACKEND` | `auto` (default), `sentence-transformers`, or `hashing`. |
| `UG_NETWORK_ENABLED` | Set to `false` to disable all outbound collection. |
| `UG_SCHEDULER_ENABLED` | Set to `false` to disable the background collection schedule. |
| `UG_RISK_WEIGHTS` | JSON object overriding risk weights, for example `{"issue_severity": 0.35}`. |
| `UG_LOG_LEVEL` | Default `INFO`. |

Do not commit `.env` files or credentials. `.env` is already in `.gitignore`.

## Command-line tools

**Backend:**

```bash
python -m app.cli migrate                       # apply database migrations
python -m app.cli serve --host 127.0.0.1 --port 8000
python -m app.cli assess-profile profile.json   # run the full pipeline for one profile
python -m app.cli refresh-resolutions           # re-read official tracker statuses
```

`assess-profile` also accepts `-` to read from stdin, `--device-id` to reuse a device, `--force` to ignore the query cache, and `--json` for machine-readable output.

**Local probe:**

```bash
cargo run -p ug-sysprobe --bin sysprobe -- --pretty            # full local scan
cargo run -p ug-sysprobe --bin sysprobe -- --matching          # only the profile that would be uploaded
```

## Status and known limitations

**Working and tested:**
- Local scanning on Linux (fixture-tested and run on Fedora) and Windows (fixture-tested; probe uses EncodedCommand + UTF-8 output and compiles for `x86_64-pc-windows-msvc`).
- Backend API, jobs, scheduler, discovery adapters, community collectors, NLP, risk engine, resolution tracking, and history: 107 tests pass and ruff is clean.
- Desktop shell: local store, sync flow, cloud opt-in, notifications (permission requested at startup), opener links including `ms-settings:windowsupdate`, and the React UI for all pages.
- Windows packaging: NSIS current-user + MSI configured; PowerShell setup/dev/build scripts included; CI builds on `windows-latest`.
- Rust workspace tests pass on Linux.

**Not yet done or not verified:**
- End-to-end run on a physical Windows machine still needs a human install of the NSIS/MSI artifact from CI (or `.\scripts\windows-build.ps1`).
- Installers are **unsigned**; Windows SmartScreen will warn until a code-signing certificate is added.
- Microsoft release-health discovery needs Graph credentials (`UG_MSGRAPH_*`) and is untested without them; MSRC CVRF works without credentials.
- PostgreSQL is supported by configuration but has not been verified with a live server. Tests use SQLite.
- Community sources depend on third-party sites and their rate limits. Results can be partial.
- The scoring model is deterministic and documented but has not been calibrated against a labelled dataset.
- V1 never installs anything. Automatic installation, driver removal, kernel upgrades, and BIOS changes are out of scope.

## Download website

The public landing page lives in [`website/`](website/). It uses the UpdateGuard brand thumbnail as a full-bleed hero and links to GitHub Releases for Windows (NSIS/MSI) and Linux (`.deb` / `.rpm` / AppImage).

Preview locally:

```bash
cd website
python3 -m http.server 4173
# open http://127.0.0.1:4173
```

**Live URLs**
- Website (Vercel): https://updateguard-site.vercel.app
- Website (Render): https://updateguard-site.onrender.com
- Backend API (Render): https://updateguard-backend.onrender.com
  - Health: https://updateguard-backend.onrender.com/health
  - Docs: https://updateguard-backend.onrender.com/docs

In the desktop app, open **Settings**, set the backend URL to `https://updateguard-backend.onrender.com`, enable cloud analysis, then sync.

Dashboards: [Vercel site](https://vercel.com/luik-viper/updateguard-site) · [Render site](https://dashboard.render.com/static/srv-dcg322uc6qcc73b1ukjg) · [Render backend](https://dashboard.render.com/web/srv-dcg7hjks728c73c21vm0).

The free backend uses SQLite on an ephemeral disk (data can reset after sleep/redeploy). Free Postgres is already used by another service in this Render workspace; attach a dedicated database when available. Free web services also spin down after ~15 minutes of inactivity, so the first request after idle can be slow.

## Documentation

- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md): components, data flow, scoring model, resolution tracking, privacy, and extension points.

Planned: a data-sources reference (`docs/DATA_SOURCES.md`) with the full credential setup for each source, and a roadmap.
