# UpdateGuard — Update Lifecycle & User Reporting Features

This document proposes and details four user-facing features for managing the full update lifecycle inside UpdateGuard:

1. **Update status visibility** — know whether an update is pending, needed, already applied, or blocked.
2. **In-app update execution** — trigger the update for a specific item directly from UpdateGuard.
3. **Rollback / downgrade + problem reporting** — revert a problematic update and report the issue.
4. **Vendor-website reporting** — report the problem to the actual vendor (e.g. NVIDIA for graphics) with a pre-filled report draft and a login redirect.

---

## 1. Update Status Visibility ("Yet to do" vs "Needed to be updated")

### Goal
Give the user a clear, at-a-glance status for every discovered update so they know whether action is required, already done, or blocked.

### Proposed statuses

| Status | Meaning | Visual cue |
|--------|---------|------------|
| `pending` | Update discovered, not yet acted on | Grey / clock icon |
| `needed` | Update is recommended (risk score low, confidence high) | Blue / arrow-down icon |
| `available` | Update exists but is optional or lower priority | Cyan / info icon |
| `installed` | Update confirmed applied on the system | Green / checkmark icon |
| `blocked` | Cannot install (dependency, hardware incompatibility, admin rights, etc.) | Orange / lock icon |
| `failed` | Installation was attempted but did not succeed | Red / alert icon |
| `rolled-back` | Update was installed then reverted | Purple / undo icon |

### How status is determined
- **Local scan** (`crates/sysprobe`) reads installed driver/firmware/OS versions and compares them to discovered candidates.
- **Version comparison** uses semver-like parsing where available, falling back to build/date strings.
- **User action history** stored in the local SQLite database (`crates/ugclient`) marks items as `installed`, `failed`, or `rolled-back`.
- **Cloud analysis** (optional) can mark an item as `blocked` if community reports show widespread failures for that exact version.

### UI placement
- Overview screen: status chip next to each update card.
- Settings → Update history: full list with timestamps.
- Filter bar: show only `pending`, `needed`, `installed`, `failed`, etc.

---

## 2. In-App Update Execution ("Update from UpdateGuard itself")

### Goal
Let the user initiate the installation of a specific update without leaving UpdateGuard, while respecting the V1 principle that UpdateGuard **never silently modifies the system** — every action is performed by the user, using the vendor's own tools.

### Design

#### a) "Update" button on each update card
Each pending/needed update card gets an **Update** button. Clicking it opens a confirmation dialog showing:

- Component name (e.g. "NVIDIA GeForce RTX 4070 driver")
- Current version → Target version
- Source (NVIDIA, Microsoft, Fedora Bodhi, LVFS, etc.)
- Download size (if known)
- Risk score and confidence score
- Link to release notes / changelog

#### b) What happens after confirmation
UpdateGuard does **not** download or install binaries itself. Instead it:

1. **Opens the vendor download page** in the system browser (e.g. NVIDIA driver download page).
2. **Or launches the vendor's official updater** with the correct arguments (e.g. `fwupdtool install <device>` for LVFS, Windows Update via `ms-settings:windowsupdate`, etc.).
3. **Logs the intent** in the local database (`update_attempts` table) with:
   - Component ID
   - Target version
   - Timestamp
   - Method (vendor-website, vendor-tool, manual)
4. **Polls or waits** for the next local scan to detect whether the version changed, then flips the status to `installed` or `failed`.

#### c) Admin rights
If an update requires administrator privileges, UpdateGuard shows a banner: *"This update requires administrator rights. You will be prompted by the installer."* It never requests elevation itself.

#### d) Keyboard shortcut / command palette
- `Ctrl + U` (or `Cmd + U`) on a selected update card → triggers update flow.
- Command palette: "Update: [component name]".

---

## 3. Rollback / Downgrade + Problem Reporting

### Goal
If an installed update causes problems, the user can roll back to the previous version and report the issue to UpdateGuard's database and/or the vendor.

### a) Rollback / Downgrade

#### Eligibility
An update is eligible for rollback only if:
- It is marked `installed` in the local history.
- The previous version is known (recorded during the prior scan).
- A downgrade path exists (vendor provides older installer, or `fwupd`/`winget` supports rollback).

#### UI
- On the update card: **"Rollback" button** (visible only for `installed` updates).
- Confirmation dialog warns: *"Rolling back will return [component] to version X. Any changes made after the update may be affected."*

#### Execution
- Launch the vendor's older installer / rollback tool (same approach as section 2).
- Log the rollback attempt in the database (`rollback_attempts` table).
- After rollback, rescan; if version changed, status becomes `rolled-back`.

#### Limitations (V1)
- Rollback for OS kernel updates, BIOS/firmware, and Windows cumulative updates may not be supported by vendors. UpdateGuard shows *"Rollback not supported for this update type"* when applicable.

### b) Problem Reporting

After an update fails or causes issues, the user can file a problem report from the update card:

#### Report fields (pre-filled by UpdateGuard)
| Field | Source |
|-------|--------|
| Component | sysprobe hardware ID |
| Component name | UI display name |
| Previous version | local scan history |
| New version (problematic) | discovered candidate |
| Update date | from `update_attempts` |
| Symptoms | user-selected checklist (e.g. boot failure, graphical glitches, performance drop, BSOD, no change) |
| Severity | user-selected (Low / Medium / High / Critical) |
| Description | free-text user input |
| System snapshot | anonymized hardware profile (CPU, GPU, OS, kernel build) |

#### Where the report goes
1. **Local first** — saved to `user_reports` table in the local SQLite DB.
2. **Optional cloud sync** — if cloud analysis is enabled, the report (without personal data) is sent to UpdateGuard's backend and stored in the community reports database.
3. **Vendor website** — see section 4 for redirect to NVIDIA / Microsoft / etc.

---

## 4. Vendor-Website Reporting ("Report on NVIDIA website, etc.")

### Goal
When the problem is with a specific vendor's update (e.g. an NVIDIA graphics driver), UpdateGuard should redirect the user to the correct vendor reporting page with a pre-filled draft of what to post, requiring only that the user logs in.

### a) Vendor mapping table

UpdateGuard maintains a mapping of component vendors to their official bug/report pages:

| Vendor / category | Report URL pattern | Login required? | Notes |
|-------------------|-------------------|-----------------|-------|
| NVIDIA (graphics drivers) | `https://www.nvidia.com/en-us/drivers/bug/` | Yes | NVIDIA account |
| NVIDIA (GeForce) | `https://forums.geforce.com/` | Yes | NVIDIA account |
| AMD (graphics drivers) | `https://community.amd.com/` | Yes | AMD account |
| Intel (drivers) | `https://www.intel.com/content/www/us/en/support/contact-us.html` | Yes | Intel account |
| Microsoft (Windows Update) | `https://aka.ms/win11feedback` / Feedback Hub | Yes | Microsoft account |
| Fedora (Bodhi) | `https://bodhi.fedoraproject.org/` | Yes | FAS account |
| Ubuntu (Launchpad) | `https://bugs.launchpad.net/` | Yes | Launchpad account |
| Kernel.org (Linux kernel) | `https://bugzilla.kernel.org/` | Yes | Bugzilla account |
| LVFS / fwupd (firmware) | `https://gitlab.freedesktop.org/fwupd/fwupd/-/issues` | Yes | GitLab account |

### b) Redirect flow

1. User clicks **"Report to vendor"** on a problem report card.
2. UpdateGuard detects the vendor from the component's hardware ID / source.
3. It builds a **report draft** in markdown/plain text:

```
Title: Problem with [Component Name] after update to version [X]

Component: [Component Name]
Hardware ID: [PCI/USB/vendor ID]
Previous version: [Y]
New version: [X]
Operating System: [Windows 11 23H2 / Fedora 41 / etc.]

Symptoms:
- [User-selected symptoms]

Description:
[User description]

Steps to reproduce:
1. Installed update [X] via UpdateGuard.
2. [User-provided steps]

Expected behavior:
[...]

Actual behavior:
[...]

Reported via: UpdateGuard
```

4. UpdateGuard opens the vendor URL in the system browser **with the draft pre-filled** where the website supports it:
   - If the vendor page supports URL query parameters for the body/title (e.g. GitHub, GitLab), append them.
   - Otherwise, open the page and copy the draft to the clipboard automatically, showing a toast: *"Report draft copied to clipboard. Log in and paste it into the form."*
5. The user logs in to the vendor site, pastes/submits the report.

### c) Integration with UpdateGuard database

When the user submits a vendor report:
- They can mark in UpdateGuard: *"I reported this to [vendor]"* → the `vendor_reported` flag is set in `user_reports`.
- UpdateGuard tracks whether the vendor later marks the issue as resolved (via community data or manual status check) and can notify the user: *"NVIDIA has acknowledged this driver issue."*

---

## Database schema additions (suggested)

```sql
-- Track update attempts and status history
CREATE TABLE update_status_history (
    id INTEGER PRIMARY KEY,
    component_id TEXT NOT NULL,
    component_name TEXT NOT NULL,
    vendor TEXT NOT NULL,
    from_version TEXT,
    to_version TEXT,
    status TEXT NOT NULL,          -- pending, needed, installed, failed, rolled-back, blocked
    method TEXT,                   -- vendor-website, vendor-tool, manual, rollback
    attempted_at TIMESTAMP,
    completed_at TIMESTAMP,
    notes TEXT
);

-- User problem reports
CREATE TABLE user_reports (
    id INTEGER PRIMARY KEY,
    component_id TEXT NOT NULL,
    component_name TEXT NOT NULL,
    previous_version TEXT,
    new_version TEXT,
    symptoms TEXT,                 -- JSON array
    severity TEXT,
    description TEXT,
    system_snapshot TEXT,          -- JSON anonymized profile
    created_at TIMESTAMP,
    cloud_synced INTEGER DEFAULT 0,
    vendor_reported INTEGER DEFAULT 0,
    vendor TEXT,                   -- nvidia, amd, microsoft, etc.
    vendor_report_url TEXT
);

-- Rollback attempts
CREATE TABLE rollback_attempts (
    id INTEGER PRIMARY KEY,
    component_id TEXT NOT NULL,
    from_version TEXT,
    to_version TEXT,
    attempted_at TIMESTAMP,
    success INTEGER,
    notes TEXT
);
```

---

## CLI examples (future)

```bash
# List updates with status
updateguard status --pending

# Mark an update as installed manually
updateguard mark-installed --component nvidia-gpu-driver --version 560.94

# Report a problem
updateguard report --component nvidia-gpu-driver --severity high --symptom bsod

# Open vendor report page in browser
updateguard report-vendor --component nvidia-gpu-driver
```

---

## 5. Rollback to Previous Stable Version When Problems Arise

### Goal
If any installed update causes problems — system instability, crashes, performance drops, or hardware malfunctions — the user can roll back that specific component to its previous stable version directly from UpdateGuard.

### When to roll back
A rollback is recommended when:
- The newly installed update is marked as `failed` after a rescan.
- The user manually reports a problem (see section 3b).
- Community data in the cloud shows widespread failures for that exact version.
- The user simply wants to return to the version that was working before.

### How rollback to previous stable version works

#### a) Detect the previous stable version
UpdateGuard stores the last known working version for every component during each local scan in the local SQLite database:

| Component | Previous version | Current version | Status |
|-----------|-----------------|-----------------|--------|
| NVIDIA driver | 551.86 | 560.94 | `installed` → problem reported |

The "previous stable version" is the version that was installed and working immediately before the problematic update.

#### b) Rollback button
On any update card marked `installed` or `failed`, a **Rollback to stable** button appears.

Clicking it opens a confirmation dialog showing:
- Component name
- Current (problematic) version → Previous stable version
- Warning: *"Rolling back will return [component] to version X. Settings or changes made after the update may be reset."*

#### c) Execution
UpdateGuard does **not** uninstall or replace drivers silently (V1 principle). Instead it:
1. Launches the vendor's older installer for the previous stable version (e.g. NVIDIA driver archive, Intel driver archive, Microsoft Update Catalog KB uninstaller, or `fwupdtool rollback` for LVFS firmware).
2. Opens the vendor download page for the previous version if no direct installer is available.
3. Logs the rollback attempt in the `rollback_attempts` table (see schema below).
4. Triggers a rescan; if the version is detected as the previous stable one, status flips to `rolled-back`.

#### d) Automatic suggestion
If cloud analysis is enabled and UpdateGuard receives community reports that a specific version is causing failures for the same hardware ID, it shows a banner on that component:

> ⚠️ Community reports indicate version 560.94 is causing issues on hardware like yours.  
> **Roll back to 551.86 (previous stable)**

### Database schema for rollback tracking

```sql
CREATE TABLE rollback_attempts (
    id INTEGER PRIMARY KEY,
    component_id TEXT NOT NULL,
    component_name TEXT NOT NULL,
    from_version TEXT NOT NULL,          -- problematic version
    to_version TEXT NOT NULL,            -- previous stable version
    vendor TEXT NOT NULL,
    method TEXT,                         -- vendor-installer, vendor-website, fwupd, manual
    attempted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    completed_at TIMESTAMP,
    success INTEGER DEFAULT 0,           -- 0 = pending, 1 = success, 2 = failed
    reason TEXT,                         -- user-provided reason for rollback
    notes TEXT
);
```

### CLI example

```bash
# Roll back a component to its previous stable version
updateguard rollback --component nvidia-gpu-driver --to-version 551.86 --reason "BSOD after driver update"

# List components eligible for rollback
updateguard rollback --eligible
```

---

## Summary of user flow

1. **Scan** → UpdateGuard lists updates with status chips (`pending`, `needed`, `installed`, `failed`, `rolled-back`, etc.).
2. **Update** → User clicks **Update**; UpdateGuard opens the vendor page/tool and logs the attempt.
3. **Problem arises** → User clicks **Report problem** and/or **Rollback to stable**.
4. **Rollback** → UpdateGuard opens the vendor's installer/page for the previous stable version, logs the attempt, and re-scans to confirm the component is back on the working version.
5. **Report** → UpdateGuard pre-fills a report draft, opens the vendor's website (e.g. NVIDIA), copies the draft to clipboard, and the user logs in and submits.
6. **Follow-up** → UpdateGuard stores the report locally and (optionally) syncs to the community database so other users can see the issue.

---

## Out of scope for V1

- Automatic silent installation or removal of drivers/kernels/firmware.
- Automatic BIOS flashing.
- Calibrated risk scoring against a labelled dataset.
- Verified end-to-end Windows rollback paths (Windows probe is fixture-tested only).
