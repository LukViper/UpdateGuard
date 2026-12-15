//! Local SQLite store. Everything here stays on the machine.

use std::path::Path;
use std::sync::Mutex;

use chrono::{DateTime, Utc};
use rusqlite::{params, Connection, OptionalExtension};
use serde::{de::DeserializeOwned, Deserialize, Serialize};
use serde_json::Value;
use sysprobe::{SystemProfile, VersionChange};

use crate::error::Result;

const SCHEMA: &str = r#"
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS scans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scanned_at TEXT NOT NULL,
    profile TEXT NOT NULL,
    warnings INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS version_changes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scan_id INTEGER NOT NULL REFERENCES scans(id) ON DELETE CASCADE,
    subject TEXT NOT NULL, name TEXT NOT NULL, kind TEXT NOT NULL,
    from_version TEXT, to_version TEXT, detected_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, value TEXT NOT NULL, fetched_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS network_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL, method TEXT NOT NULL, url TEXT NOT NULL, purpose TEXT NOT NULL,
    status INTEGER, bytes_sent INTEGER NOT NULL DEFAULT 0, bytes_received INTEGER NOT NULL DEFAULT 0,
    duration_ms INTEGER NOT NULL DEFAULT 0, error TEXT
);
CREATE TABLE IF NOT EXISTS pending_marks (
    device_update_id INTEGER PRIMARY KEY, mark TEXT, note TEXT, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS notifications_shown (id INTEGER PRIMARY KEY, shown_at TEXT NOT NULL);
"#;

const MAX_SCANS: i64 = 200;
const MAX_LOG: i64 = 2000;

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(default)]
pub struct Settings {
    pub backend_url: String,
    /// Off by default: nothing is sent until the user enables cloud analysis.
    pub cloud_sync: bool,
    pub auto_sync: bool,
    pub sync_interval_minutes: u32,
    pub theme: String,
    pub desktop_notifications: bool,
}

impl Default for Settings {
    fn default() -> Self {
        Settings {
            backend_url: "https://updateguard-backend.onrender.com".into(),
            cloud_sync: false,
            auto_sync: true,
            sync_interval_minutes: 360,
            theme: "dark".into(),
            desktop_notifications: true,
        }
    }
}

impl Settings {
    pub fn validate(&self) -> std::result::Result<(), String> {
        let u = url::Url::parse(&self.backend_url).map_err(|e| format!("backend URL: {e}"))?;
        let local = matches!(u.host_str(), Some("127.0.0.1" | "localhost" | "::1" | "[::1]"));
        if u.scheme() != "https" && !(u.scheme() == "http" && local) {
            return Err("backend URL must use https (plain http is only allowed for localhost)".into());
        }
        if !(15..=10080).contains(&self.sync_interval_minutes) {
            return Err("sync interval must be between 15 minutes and 7 days".into());
        }
        if !matches!(self.theme.as_str(), "dark" | "light") {
            return Err("theme must be dark or light".into());
        }
        Ok(())
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct DeviceCredentials {
    pub device_id: String,
    pub token: String,
    pub backend_url: String,
}

#[derive(Debug, Clone, Serialize)]
pub struct ScanSummary {
    pub id: i64,
    pub scanned_at: String,
    pub warnings: i64,
}

#[derive(Debug, Clone, Serialize)]
pub struct StoredChange {
    pub scan_id: i64,
    pub subject: String,
    pub name: String,
    pub kind: String,
    pub from: Option<String>,
    pub to: Option<String>,
    pub detected_at: String,
}

#[derive(Debug, Clone, Serialize)]
pub struct NetworkEntry {
    pub id: i64,
    pub at: String,
    pub method: String,
    pub url: String,
    pub purpose: String,
    pub status: Option<i64>,
    pub bytes_sent: i64,
    pub bytes_received: i64,
    pub duration_ms: i64,
    pub error: Option<String>,
}

#[derive(Debug, Clone, Serialize)]
pub struct Cached {
    pub value: Value,
    pub fetched_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct PendingMark {
    pub device_update_id: i64,
    pub mark: Option<String>,
    pub note: Option<String>,
}

pub struct Store {
    conn: Mutex<Connection>,
}

fn now() -> String {
    Utc::now().to_rfc3339()
}

impl Store {
    pub fn open(path: &Path) -> Result<Store> {
        if let Some(dir) = path.parent() {
            let _ = std::fs::create_dir_all(dir);
        }
        let conn = Connection::open(path)?;
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            let _ = std::fs::set_permissions(path, std::fs::Permissions::from_mode(0o600));
        }
        Self::init(conn)
    }

    pub fn in_memory() -> Result<Store> {
        Self::init(Connection::open_in_memory()?)
    }

    fn init(conn: Connection) -> Result<Store> {
        conn.pragma_update(None, "foreign_keys", "ON")?;
        conn.pragma_update(None, "journal_mode", "WAL")?;
        conn.execute_batch(SCHEMA)?;
        Ok(Store { conn: Mutex::new(conn) })
    }

    fn with<T>(&self, f: impl FnOnce(&Connection) -> rusqlite::Result<T>) -> Result<T> {
        let conn = self.conn.lock().unwrap_or_else(|p| p.into_inner());
        Ok(f(&conn)?)
    }

    // ------------------------------------------------------------------ key/value

    fn get_kv<T: DeserializeOwned>(&self, key: &str) -> Result<Option<T>> {
        let raw: Option<String> = self.with(|c| c.query_row("SELECT value FROM settings WHERE key = ?1", [key], |r| r.get(0)).optional())?;
        Ok(match raw {
            Some(s) => Some(serde_json::from_str(&s)?),
            None => None,
        })
    }

    fn set_kv<T: Serialize>(&self, key: &str, value: &T) -> Result<()> {
        let s = serde_json::to_string(value)?;
        self.with(|c| c.execute("INSERT INTO settings(key, value) VALUES (?1, ?2) ON CONFLICT(key) DO UPDATE SET value = excluded.value", params![key, s]))?;
        Ok(())
    }

    fn delete_kv(&self, key: &str) -> Result<()> {
        self.with(|c| c.execute("DELETE FROM settings WHERE key = ?1", [key]))?;
        Ok(())
    }

    pub fn settings(&self) -> Result<Settings> {
        Ok(self.get_kv("settings")?.unwrap_or_default())
    }

    pub fn save_settings(&self, s: &Settings) -> Result<()> {
        self.set_kv("settings", s)
    }

    pub fn credentials(&self) -> Result<Option<DeviceCredentials>> {
        self.get_kv("device")
    }

    pub fn save_credentials(&self, c: &DeviceCredentials) -> Result<()> {
        self.set_kv("device", c)
    }

    pub fn clear_credentials(&self) -> Result<()> {
        self.delete_kv("device")?;
        self.with(|c| c.execute("DELETE FROM cache", []))?;
        Ok(())
    }

    pub fn meta<T: DeserializeOwned>(&self, key: &str) -> Result<Option<T>> {
        Ok(self.get_kv::<Option<T>>(&format!("meta:{key}"))?.flatten())
    }

    pub fn set_meta<T: Serialize>(&self, key: &str, value: &T) -> Result<()> {
        self.set_kv(&format!("meta:{key}"), value)
    }

    // ------------------------------------------------------------------ scans

    /// Saves a scan and records version changes relative to the previous scan.
    pub fn save_scan(&self, profile: &SystemProfile) -> Result<(i64, Vec<VersionChange>)> {
        let previous = self.latest_scan()?;
        let json = serde_json::to_string(profile)?;
        let changes = previous.as_ref().map(|(_, p)| sysprobe::diff_profiles(p, profile)).unwrap_or_default();
        let at = profile.scanned_at.to_rfc3339();
        let id = self.with(|c| {
            c.execute("INSERT INTO scans(scanned_at, profile, warnings) VALUES (?1, ?2, ?3)", params![at, json, profile.warnings.len() as i64])?;
            let id = c.last_insert_rowid();
            for ch in &changes {
                c.execute(
                    "INSERT INTO version_changes(scan_id, subject, name, kind, from_version, to_version, detected_at) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7)",
                    params![id, ch.subject, ch.name, serde_json::to_value(&ch.kind).ok().and_then(|v| v.as_str().map(String::from)).unwrap_or_default(), ch.from, ch.to, at],
                )?;
            }
            c.execute("DELETE FROM scans WHERE id NOT IN (SELECT id FROM scans ORDER BY id DESC LIMIT ?1)", [MAX_SCANS])?;
            Ok(id)
        })?;
        Ok((id, changes))
    }

    pub fn latest_scan(&self) -> Result<Option<(i64, SystemProfile)>> {
        let row: Option<(i64, String)> = self.with(|c| c.query_row("SELECT id, profile FROM scans ORDER BY id DESC LIMIT 1", [], |r| Ok((r.get(0)?, r.get(1)?))).optional())?;
        match row {
            Some((id, s)) => Ok(Some((id, serde_json::from_str(&s)?))),
            None => Ok(None),
        }
    }

    pub fn scan(&self, id: i64) -> Result<Option<SystemProfile>> {
        let row: Option<String> = self.with(|c| c.query_row("SELECT profile FROM scans WHERE id = ?1", [id], |r| r.get(0)).optional())?;
        Ok(match row {
            Some(s) => Some(serde_json::from_str(&s)?),
            None => None,
        })
    }

    pub fn scans(&self, limit: i64) -> Result<Vec<ScanSummary>> {
        self.with(|c| {
            let mut st = c.prepare("SELECT id, scanned_at, warnings FROM scans ORDER BY id DESC LIMIT ?1")?;
            let rows = st.query_map([limit], |r| Ok(ScanSummary { id: r.get(0)?, scanned_at: r.get(1)?, warnings: r.get(2)? }))?;
            rows.collect()
        })
    }

    pub fn changes(&self, limit: i64) -> Result<Vec<StoredChange>> {
        self.with(|c| {
            let mut st = c.prepare("SELECT scan_id, subject, name, kind, from_version, to_version, detected_at FROM version_changes ORDER BY id DESC LIMIT ?1")?;
            let rows = st.query_map([limit], |r| {
                Ok(StoredChange { scan_id: r.get(0)?, subject: r.get(1)?, name: r.get(2)?, kind: r.get(3)?, from: r.get(4)?, to: r.get(5)?, detected_at: r.get(6)? })
            })?;
            rows.collect()
        })
    }

    // ------------------------------------------------------------------ cache

    pub fn cache_put(&self, key: &str, value: &Value) -> Result<()> {
        let s = serde_json::to_string(value)?;
        self.with(|c| c.execute("INSERT INTO cache(key, value, fetched_at) VALUES (?1, ?2, ?3) ON CONFLICT(key) DO UPDATE SET value = excluded.value, fetched_at = excluded.fetched_at", params![key, s, now()]))?;
        Ok(())
    }

    pub fn cache_get(&self, key: &str) -> Result<Option<Cached>> {
        let row: Option<(String, String)> = self.with(|c| c.query_row("SELECT value, fetched_at FROM cache WHERE key = ?1", [key], |r| Ok((r.get(0)?, r.get(1)?))).optional())?;
        match row {
            Some((v, at)) => Ok(Some(Cached { value: serde_json::from_str(&v)?, fetched_at: at })),
            None => Ok(None),
        }
    }

    // ------------------------------------------------------------------ network log

    #[allow(clippy::too_many_arguments)]
    pub fn log_request(&self, method: &str, url: &str, purpose: &str, status: Option<u16>, sent: usize, received: usize, duration_ms: u128, error: Option<&str>) -> Result<()> {
        self.with(|c| {
            c.execute(
                "INSERT INTO network_log(at, method, url, purpose, status, bytes_sent, bytes_received, duration_ms, error) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9)",
                params![now(), method, url, purpose, status.map(i64::from), sent as i64, received as i64, duration_ms as i64, error],
            )?;
            c.execute("DELETE FROM network_log WHERE id NOT IN (SELECT id FROM network_log ORDER BY id DESC LIMIT ?1)", [MAX_LOG])
        })?;
        Ok(())
    }

    pub fn network_log(&self, limit: i64) -> Result<Vec<NetworkEntry>> {
        self.with(|c| {
            let mut st = c.prepare("SELECT id, at, method, url, purpose, status, bytes_sent, bytes_received, duration_ms, error FROM network_log ORDER BY id DESC LIMIT ?1")?;
            let rows = st.query_map([limit], |r| {
                Ok(NetworkEntry {
                    id: r.get(0)?,
                    at: r.get(1)?,
                    method: r.get(2)?,
                    url: r.get(3)?,
                    purpose: r.get(4)?,
                    status: r.get(5)?,
                    bytes_sent: r.get(6)?,
                    bytes_received: r.get(7)?,
                    duration_ms: r.get(8)?,
                    error: r.get(9)?,
                })
            })?;
            rows.collect()
        })
    }

    pub fn clear_network_log(&self) -> Result<()> {
        self.with(|c| c.execute("DELETE FROM network_log", []))?;
        Ok(())
    }

    // ------------------------------------------------------------------ marks & notifications

    pub fn queue_mark(&self, m: &PendingMark) -> Result<()> {
        self.with(|c| {
            c.execute(
                "INSERT INTO pending_marks(device_update_id, mark, note, created_at) VALUES (?1, ?2, ?3, ?4) ON CONFLICT(device_update_id) DO UPDATE SET mark = excluded.mark, note = excluded.note",
                params![m.device_update_id, m.mark, m.note, now()],
            )
        })?;
        Ok(())
    }

    pub fn pending_marks(&self) -> Result<Vec<PendingMark>> {
        self.with(|c| {
            let mut st = c.prepare("SELECT device_update_id, mark, note FROM pending_marks ORDER BY created_at")?;
            let rows = st.query_map([], |r| Ok(PendingMark { device_update_id: r.get(0)?, mark: r.get(1)?, note: r.get(2)? }))?;
            rows.collect()
        })
    }

    pub fn remove_pending_mark(&self, id: i64) -> Result<()> {
        self.with(|c| c.execute("DELETE FROM pending_marks WHERE device_update_id = ?1", [id]))?;
        Ok(())
    }

    /// Returns true the first time a notification id is seen.
    pub fn mark_notification_shown(&self, id: i64) -> Result<bool> {
        let n = self.with(|c| c.execute("INSERT OR IGNORE INTO notifications_shown(id, shown_at) VALUES (?1, ?2)", params![id, now()]))?;
        Ok(n == 1)
    }

    pub fn last_sync(&self) -> Result<Option<DateTime<Utc>>> {
        let s: Option<String> = self.meta("last_sync_at")?;
        Ok(s.and_then(|s| DateTime::parse_from_rfc3339(&s).ok()).map(|d| d.with_timezone(&Utc)))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::testutil::profile;

    #[test]
    fn settings_default_to_private_and_validate() {
        let s = Store::in_memory().unwrap();
        let mut cfg = s.settings().unwrap();
        assert!(!cfg.cloud_sync, "cloud sync must be opt-in");
        assert!(cfg.validate().is_ok());
        cfg.backend_url = "http://example.com".into();
        assert!(cfg.validate().is_err(), "plain http to a remote host must be rejected");
        cfg.backend_url = "https://updateguard.example.com".into();
        s.save_settings(&cfg).unwrap();
        assert_eq!(s.settings().unwrap().backend_url, "https://updateguard.example.com");
    }

    #[test]
    fn scans_record_version_changes() {
        let s = Store::in_memory().unwrap();
        let (_, first) = s.save_scan(&profile("7.3.3-200.fc44.x86_64")).unwrap();
        assert!(first.is_empty());
        let (id, changes) = s.save_scan(&profile("7.3.5-200.fc44.x86_64")).unwrap();
        assert_eq!(changes.len(), 1);
        assert_eq!(changes[0].to.as_deref(), Some("7.3.5-200.fc44.x86_64"));
        let stored = s.changes(10).unwrap();
        assert_eq!(stored[0].scan_id, id);
        assert_eq!(stored[0].kind, "updated");
        assert_eq!(s.latest_scan().unwrap().unwrap().0, id);
        assert_eq!(s.scans(10).unwrap().len(), 2);
    }

    #[test]
    fn cache_marks_and_notifications() {
        let s = Store::in_memory().unwrap();
        s.cache_put("updates", &serde_json::json!({"items": [1]})).unwrap();
        assert_eq!(s.cache_get("updates").unwrap().unwrap().value["items"][0], 1);
        s.queue_mark(&PendingMark { device_update_id: 4, mark: Some("installed".into()), note: None }).unwrap();
        s.queue_mark(&PendingMark { device_update_id: 4, mark: Some("issue_encountered".into()), note: Some("x".into()) }).unwrap();
        let marks = s.pending_marks().unwrap();
        assert_eq!(marks.len(), 1);
        assert_eq!(marks[0].mark.as_deref(), Some("issue_encountered"));
        assert!(s.mark_notification_shown(9).unwrap());
        assert!(!s.mark_notification_shown(9).unwrap());
    }

    #[test]
    fn network_log_and_credentials() {
        let s = Store::in_memory().unwrap();
        s.log_request("GET", "https://x/api/v1/devices/1/updates", "fetch updates", Some(200), 0, 120, 5, None).unwrap();
        assert_eq!(s.network_log(10).unwrap()[0].bytes_received, 120);
        s.save_credentials(&DeviceCredentials { device_id: "d".into(), token: "t".into(), backend_url: "u".into() }).unwrap();
        s.cache_put("k", &serde_json::json!(1)).unwrap();
        s.clear_credentials().unwrap();
        assert!(s.credentials().unwrap().is_none());
        assert!(s.cache_get("k").unwrap().is_none());
    }
}
