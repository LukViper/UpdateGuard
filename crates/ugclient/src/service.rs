//! High-level operations behind the desktop UI.

use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use chrono::Utc;
use reqwest::Method;
use serde::Serialize;
use serde_json::{json, Value};
use sysprobe::{SystemProfile, VersionChange};

use crate::api::ApiClient;
use crate::error::{Error, Result};
use crate::store::{DeviceCredentials, PendingMark, Store};

type Scanner = Box<dyn Fn() -> SystemProfile + Send + Sync>;

const JOB_TIMEOUT: Duration = Duration::from_secs(20 * 60);
const RETRY_AFTER_FAILURE_MINUTES: i64 = 15;

#[derive(Debug, Clone, Serialize)]
pub struct SyncProgress {
    pub stage: String,
    pub message: String,
}

#[derive(Debug, Clone, Serialize)]
pub struct SyncReport {
    pub device_id: String,
    pub registered_now: bool,
    pub job: Value,
    pub updates_total: u64,
    pub newly_installed: Vec<i64>,
    pub new_notifications: Vec<Value>,
    pub marks_pushed: usize,
    pub finished_at: String,
}

#[derive(Debug, Clone, Serialize)]
pub struct ScanResult {
    pub id: i64,
    pub profile: SystemProfile,
    pub changes: Vec<VersionChange>,
}

#[derive(Debug, Clone, Serialize)]
pub struct Fetched {
    pub value: Value,
    pub fetched_at: String,
    pub cached: bool,
    /// Why cached data is being shown instead of fresh data.
    pub stale_reason: Option<String>,
}

#[derive(Debug, Clone, Serialize)]
pub struct MarkOutcome {
    pub queued: bool,
    pub value: Option<Value>,
}

#[derive(Debug, Clone, Serialize)]
pub struct AppStatus {
    pub cloud_sync: bool,
    pub registered: bool,
    pub device_id: Option<String>,
    pub backend_url: String,
    pub last_scan_at: Option<String>,
    pub last_sync_at: Option<String>,
    pub last_sync_error: Option<String>,
    pub pending_marks: usize,
    pub syncing: bool,
    pub app_version: String,
}

pub struct Service {
    store: Arc<Store>,
    app_version: String,
    scanner: Scanner,
    sync_lock: Mutex<()>,
    syncing: AtomicBool,
}

fn device_subpath_allowed(sub: &str) -> bool {
    let parts: Vec<&str> = sub.split('/').collect();
    match parts.as_slice() {
        [""] | ["updates"] | ["issues"] | ["history"] | ["notifications"] | ["notification-preferences"] => true,
        ["updates", id] => !id.is_empty() && id.chars().all(|c| c.is_ascii_digit()),
        _ => false,
    }
}

fn api_path_allowed(path: &str) -> bool {
    let parts: Vec<&str> = path.split('/').collect();
    match parts.as_slice() {
        ["sources"] | ["updates"] => true,
        ["issues", id] => !id.is_empty() && id.chars().all(|c| c.is_ascii_digit()),
        _ => false,
    }
}

fn cache_key(prefix: &str, path: &str, query: &[(String, String)]) -> String {
    let mut q = query.to_vec();
    q.sort();
    let qs: Vec<String> = q.iter().map(|(k, v)| format!("{k}={v}")).collect();
    format!("{prefix}:{path}?{}", qs.join("&"))
}

fn platform_name(p: &SystemProfile) -> &'static str {
    match p.os.family.as_str() {
        "linux" => "linux",
        "windows" => "windows",
        _ => "other",
    }
}

impl Service {
    pub fn new(store: Arc<Store>, app_version: impl Into<String>) -> Service {
        Self::with_scanner(store, app_version, Box::new(sysprobe::scan))
    }

    pub fn with_scanner(store: Arc<Store>, app_version: impl Into<String>, scanner: Scanner) -> Service {
        Service { store, app_version: app_version.into(), scanner, sync_lock: Mutex::new(()), syncing: AtomicBool::new(false) }
    }

    pub fn store(&self) -> &Store {
        &self.store
    }

    // ------------------------------------------------------------------ local

    pub fn scan(&self) -> Result<ScanResult> {
        let profile = (self.scanner)();
        let (id, changes) = self.store.save_scan(&profile)?;
        Ok(ScanResult { id, profile, changes })
    }

    /// Exactly what a sync would upload, for the transparency view.
    pub fn upload_preview(&self) -> Result<Value> {
        let (_, profile) = self.store.latest_scan()?.ok_or(Error::NoScan)?;
        Ok(json!({
            "endpoint": format!("{}/api/v1/devices/{{device_id}}/profile", self.store.settings()?.backend_url.trim_end_matches('/')),
            "platform": platform_name(&profile),
            "app_version": self.app_version,
            "profile": sysprobe::to_matching_profile(&profile),
            "never_sent": [
                "host name, user names, serial numbers, MAC addresses and IP addresses",
                "file contents and paths outside system version metadata",
                "the full local scan (kept only in the local database)",
                "packages unrelated to drivers, kernels or firmware",
            ],
        }))
    }

    pub fn status(&self) -> Result<AppStatus> {
        let s = self.store.settings()?;
        let creds = self.credentials_for(&s.backend_url)?;
        Ok(AppStatus {
            cloud_sync: s.cloud_sync,
            registered: creds.is_some(),
            device_id: creds.map(|c| c.device_id),
            backend_url: s.backend_url,
            last_scan_at: self.store.scans(1)?.first().map(|x| x.scanned_at.clone()),
            last_sync_at: self.store.meta("last_sync_at")?,
            last_sync_error: self.store.meta("last_sync_error")?,
            pending_marks: self.store.pending_marks()?.len(),
            syncing: self.syncing.load(Ordering::SeqCst),
            app_version: self.app_version.clone(),
        })
    }

    /// Whether the background loop should sync now.
    pub fn sync_due(&self) -> Result<bool> {
        let s = self.store.settings()?;
        if !s.cloud_sync || !s.auto_sync || self.syncing.load(Ordering::SeqCst) {
            return Ok(false);
        }
        let now = Utc::now();
        if let Some(at) = self.store.meta::<String>("last_sync_attempt_at")?.and_then(|t| chrono::DateTime::parse_from_rfc3339(&t).ok()) {
            if self.store.meta::<String>("last_sync_error")?.is_some() && (now - at.with_timezone(&Utc)).num_minutes() < RETRY_AFTER_FAILURE_MINUTES {
                return Ok(false);
            }
        }
        Ok(match self.store.last_sync()? {
            Some(last) => (now - last).num_minutes() >= i64::from(s.sync_interval_minutes),
            None => true,
        })
    }

    fn credentials_for(&self, backend_url: &str) -> Result<Option<DeviceCredentials>> {
        Ok(self.store.credentials()?.filter(|c| c.backend_url == backend_url))
    }

    fn cloud_client(&self) -> Result<(ApiClient, Option<DeviceCredentials>)> {
        let s = self.store.settings()?;
        if !s.cloud_sync {
            return Err(Error::CloudDisabled);
        }
        let creds = self.credentials_for(&s.backend_url)?;
        let client = ApiClient::new(&s.backend_url, creds.as_ref().map(|c| c.token.clone()), self.store.clone())?;
        Ok((client, creds))
    }

    // ------------------------------------------------------------------ sync

    pub fn sync(&self, force_refresh: bool, progress: &dyn Fn(SyncProgress)) -> Result<SyncReport> {
        let _guard = self.sync_lock.try_lock().map_err(|_| Error::Invalid("a sync is already running".into()))?;
        self.syncing.store(true, Ordering::SeqCst);
        self.store.set_meta("last_sync_attempt_at", &Utc::now().to_rfc3339())?;
        let result = self.sync_inner(force_refresh, progress);
        self.syncing.store(false, Ordering::SeqCst);
        match &result {
            Ok(r) => {
                self.store.set_meta("last_sync_at", &r.finished_at)?;
                self.store.set_meta::<Option<String>>("last_sync_error", &None)?;
            }
            Err(e) if !matches!(e, Error::CloudDisabled) => {
                self.store.set_meta("last_sync_error", &Some(e.to_string()))?;
            }
            Err(_) => {}
        }
        result
    }

    fn sync_inner(&self, force_refresh: bool, progress: &dyn Fn(SyncProgress)) -> Result<SyncReport> {
        let say = |stage: &str, message: &str| progress(SyncProgress { stage: stage.into(), message: message.into() });
        let (client, creds) = self.cloud_client()?;
        let settings = self.store.settings()?;

        say("scan", "Scanning hardware, drivers and OS locally");
        let scan = self.scan()?;
        let matching = sysprobe::to_matching_profile(&scan.profile);

        let mut registered_now = false;
        let mut newly_installed = Vec::new();
        let creds = match creds {
            Some(c) => {
                say("upload", "Sending matching profile (hardware IDs and versions only)");
                let auth = ApiClient::new(&settings.backend_url, Some(c.token.clone()), self.store.clone())?;
                match auth.send(Method::PUT, &format!("api/v1/devices/{}/profile", c.device_id), &matching, "upload matching profile") {
                    Ok(v) => {
                        newly_installed = v["newly_installed"].as_array().map(|a| a.iter().filter_map(Value::as_i64).collect()).unwrap_or_default();
                        c
                    }
                    Err(Error::Http { status: 401 | 404, .. }) => {
                        say("register", "Server no longer knows this device; registering again");
                        registered_now = true;
                        self.register(&client, &settings.backend_url, &scan.profile, &matching)?
                    }
                    Err(e) => return Err(e),
                }
            }
            None => {
                say("register", "Registering this device anonymously");
                registered_now = true;
                self.register(&client, &settings.backend_url, &scan.profile, &matching)?
            }
        };
        let api = ApiClient::new(&settings.backend_url, Some(creds.token.clone()), self.store.clone())?;
        let dev = format!("api/v1/devices/{}", creds.device_id);

        let marks_pushed = self.push_marks(&api, &dev)?;

        say("assess", "Collecting official releases and community reports");
        let force = if force_refresh { "true" } else { "false" };
        let job = api.request(Method::POST, &format!("{dev}/assess"), &[("force".into(), force.into())], None, "start assessment")?;
        let job_id = job["id"].as_str().ok_or_else(|| Error::Job("backend returned no job id".into()))?.to_string();
        let job = self.wait_for_job(&api, &job_id, &say)?;

        say("fetch", "Downloading assessment results");
        let updates = self.fetch_and_cache(&api, "dev", &dev, "updates", &[("status".into(), "all".into())], "fetch updates")?;
        for (sub, q, purpose) in [
            ("updates", vec![], "fetch pending updates"),
            ("history", vec![], "fetch risk history"),
            ("notification-preferences", vec![], "fetch notification preferences"),
            ("issues", vec![], "fetch community issues"),
        ] {
            self.fetch_and_cache(&api, "dev", &dev, sub, &q, purpose)?;
        }
        self.fetch_and_cache(&api, "api", "api/v1", "sources", &[], "fetch source status")?;

        let pending = api.get(&format!("{dev}/notifications"), &[("undelivered".into(), "true".into())], "fetch new notifications")?;
        let mut fresh = Vec::new();
        let mut ids = Vec::new();
        for n in pending.as_array().cloned().unwrap_or_default() {
            if let Some(id) = n["id"].as_i64() {
                ids.push(id);
                if self.store.mark_notification_shown(id)? {
                    fresh.push(n);
                }
            }
        }
        if !ids.is_empty() {
            api.send(Method::POST, &format!("{dev}/notifications/ack"), &json!({ "ids": ids }), "acknowledge delivered notifications")?;
        }
        self.fetch_and_cache(&api, "dev", &dev, "notifications", &[], "fetch notification history")?;

        Ok(SyncReport {
            device_id: creds.device_id,
            registered_now,
            job,
            updates_total: updates["total"].as_u64().unwrap_or(0),
            newly_installed,
            new_notifications: fresh,
            marks_pushed,
            finished_at: Utc::now().to_rfc3339(),
        })
    }

    fn register(&self, client: &ApiClient, backend_url: &str, profile: &SystemProfile, matching: &sysprobe::MatchingProfile) -> Result<DeviceCredentials> {
        let body = json!({ "platform": platform_name(profile), "app_version": self.app_version, "profile": matching });
        let v = client.send(Method::POST, "api/v1/devices", &body, "register device and upload matching profile")?;
        let creds = DeviceCredentials {
            device_id: v["device_id"].as_str().ok_or_else(|| Error::Invalid("registration returned no device id".into()))?.to_string(),
            token: v["token"].as_str().ok_or_else(|| Error::Invalid("registration returned no token".into()))?.to_string(),
            backend_url: backend_url.to_string(),
        };
        self.store.clear_credentials()?;
        self.store.save_credentials(&creds)?;
        Ok(creds)
    }

    fn push_marks(&self, api: &ApiClient, dev: &str) -> Result<usize> {
        let mut pushed = 0;
        for m in self.store.pending_marks()? {
            let body = json!({ "mark": m.mark, "note": m.note });
            match api.send(Method::POST, &format!("{dev}/updates/{}/mark", m.device_update_id), &body, "send queued update mark") {
                Ok(_) => {
                    self.store.remove_pending_mark(m.device_update_id)?;
                    pushed += 1;
                }
                Err(Error::Http { status: 404 | 422, .. }) => {
                    log::warn!("dropping stale mark for device update {}", m.device_update_id);
                    self.store.remove_pending_mark(m.device_update_id)?;
                }
                Err(e) => return Err(e),
            }
        }
        Ok(pushed)
    }

    fn wait_for_job(&self, api: &ApiClient, job_id: &str, say: &dyn Fn(&str, &str)) -> Result<Value> {
        let started = Instant::now();
        let mut delay = Duration::from_millis(800);
        loop {
            std::thread::sleep(delay);
            let job = api.get(&format!("api/v1/jobs/{job_id}"), &[], "poll assessment job")?;
            match job["status"].as_str() {
                Some("succeeded") => return Ok(job),
                Some("failed") => return Err(Error::Job(job["error"].as_str().unwrap_or("unknown error").to_string())),
                Some(s) => say("assess", &format!("Assessment {s} ({}s)", started.elapsed().as_secs())),
                None => return Err(Error::Job("malformed job response".into())),
            }
            if started.elapsed() > JOB_TIMEOUT {
                return Err(Error::Job("assessment did not finish within 20 minutes; results will appear after the next sync".into()));
            }
            delay = (delay + Duration::from_millis(700)).min(Duration::from_secs(5));
        }
    }

    fn fetch_and_cache(&self, api: &ApiClient, prefix: &str, base: &str, sub: &str, query: &[(String, String)], purpose: &str) -> Result<Value> {
        let path = if sub.is_empty() { base.to_string() } else { format!("{base}/{sub}") };
        let v = api.get(&path, query, purpose)?;
        self.store.cache_put(&cache_key(prefix, sub, query), &v)?;
        Ok(v)
    }

    // ------------------------------------------------------------------ reads

    fn read(&self, prefix: &str, sub: &str, query: &[(String, String)], refresh: bool, purpose: &str) -> Result<Fetched> {
        let key = cache_key(prefix, sub, query);
        let cached = self.store.cache_get(&key)?;
        let from_cache = |reason: String| match &cached {
            Some(c) => Ok(Fetched { value: c.value.clone(), fetched_at: c.fetched_at.clone(), cached: true, stale_reason: Some(reason) }),
            None => Err(Error::NotCached(reason)),
        };
        if !refresh {
            if let Some(c) = &cached {
                return Ok(Fetched { value: c.value.clone(), fetched_at: c.fetched_at.clone(), cached: true, stale_reason: None });
            }
        }
        let (api, creds) = match self.cloud_client() {
            Ok(x) => x,
            Err(e @ Error::CloudDisabled) => return from_cache(e.to_string()),
            Err(e) => return Err(e),
        };
        let base = match prefix {
            "dev" => format!("api/v1/devices/{}", creds.ok_or(Error::NotRegistered)?.device_id),
            _ => "api/v1".to_string(),
        };
        match self.fetch_and_cache(&api, prefix, &base, sub, query, purpose) {
            Ok(v) => Ok(Fetched { value: v, fetched_at: Utc::now().to_rfc3339(), cached: false, stale_reason: None }),
            Err(e @ Error::Network(_)) => from_cache(e.to_string()),
            Err(e) => Err(e),
        }
    }

    /// GET a device-scoped resource (`updates`, `updates/12`, `issues`, `history`, ...).
    pub fn device_get(&self, sub: &str, query: &[(String, String)], refresh: bool) -> Result<Fetched> {
        let sub = sub.trim_matches('/');
        if !device_subpath_allowed(sub) {
            return Err(Error::Invalid(format!("unsupported resource: {sub}")));
        }
        self.read("dev", sub, query, refresh, &format!("fetch {}", if sub.is_empty() { "device record" } else { sub }))
    }

    /// GET a global resource (`sources`, `issues/5`, `updates`).
    pub fn api_get(&self, path: &str, query: &[(String, String)], refresh: bool) -> Result<Fetched> {
        let path = path.trim_matches('/');
        if !api_path_allowed(path) {
            return Err(Error::Invalid(format!("unsupported resource: {path}")));
        }
        self.read("api", path, query, refresh, &format!("fetch {path}"))
    }

    /// Records a user mark; queued locally when the backend is unreachable or cloud sync is off.
    pub fn mark(&self, device_update_id: i64, mark: Option<String>, note: Option<String>) -> Result<MarkOutcome> {
        if let Some(m) = &mark {
            if !matches!(m.as_str(), "installed" | "issue_encountered" | "issue_resolved") {
                return Err(Error::Invalid(format!("unknown mark {m}")));
            }
        }
        let pending = PendingMark { device_update_id, mark: mark.clone(), note: note.clone() };
        let (api, creds) = match self.cloud_client() {
            Ok((a, Some(c))) => (a, c),
            Ok((_, None)) | Err(Error::CloudDisabled) => {
                self.store.queue_mark(&pending)?;
                return Ok(MarkOutcome { queued: true, value: None });
            }
            Err(e) => return Err(e),
        };
        let path = format!("api/v1/devices/{}/updates/{device_update_id}/mark", creds.device_id);
        match api.send(Method::POST, &path, &json!({ "mark": mark, "note": note }), "record update mark") {
            Ok(v) => Ok(MarkOutcome { queued: false, value: Some(v) }),
            Err(Error::Network(_)) => {
                self.store.queue_mark(&pending)?;
                Ok(MarkOutcome { queued: true, value: None })
            }
            Err(e) => Err(e),
        }
    }

    pub fn put_notification_prefs(&self, prefs: &Value) -> Result<Value> {
        let (api, creds) = self.cloud_client()?;
        let creds = creds.ok_or(Error::NotRegistered)?;
        let v = api.send(Method::PUT, &format!("api/v1/devices/{}/notification-preferences", creds.device_id), prefs, "save notification preferences")?;
        self.store.cache_put(&cache_key("dev", "notification-preferences", &[]), &v)?;
        Ok(v)
    }

    /// Deletes server-side data for this device (if reachable) and forgets local credentials.
    pub fn forget_device(&self, local_only: bool) -> Result<()> {
        if !local_only {
            let (api, creds) = self.cloud_client()?;
            if let Some(c) = creds {
                match api.delete(&format!("api/v1/devices/{}", c.device_id), "delete device data on server") {
                    Ok(_) | Err(Error::Http { status: 401 | 404, .. }) => {}
                    Err(e) => return Err(e),
                }
            }
        }
        self.store.clear_credentials()?;
        self.store.set_meta::<Option<String>>("last_sync_at", &None)?;
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::store::Settings;
    use std::io::{BufRead, BufReader, Read, Write};
    use std::net::TcpListener;

    type Handler = Arc<dyn Fn(&str, &str, &Value) -> (u16, Value) + Send + Sync>;

    /// Minimal HTTP/1.1 server for deterministic tests. Records (method, path?query, body).
    struct MockServer {
        url: String,
        calls: Arc<Mutex<Vec<(String, String, Value)>>>,
    }

    impl MockServer {
        fn start(handler: Handler) -> MockServer {
            let listener = TcpListener::bind("127.0.0.1:0").unwrap();
            let url = format!("http://{}", listener.local_addr().unwrap());
            let calls = Arc::new(Mutex::new(Vec::new()));
            let rec = calls.clone();
            std::thread::spawn(move || {
                for stream in listener.incoming().flatten() {
                    let mut reader = BufReader::new(stream.try_clone().unwrap());
                    let mut line = String::new();
                    if reader.read_line(&mut line).is_err() || line.is_empty() {
                        continue;
                    }
                    let mut parts = line.split_whitespace();
                    let method = parts.next().unwrap_or("").to_string();
                    let target = parts.next().unwrap_or("").to_string();
                    let mut len = 0usize;
                    loop {
                        let mut h = String::new();
                        reader.read_line(&mut h).unwrap();
                        if h == "\r\n" || h.is_empty() {
                            break;
                        }
                        if let Some(v) = h.to_ascii_lowercase().strip_prefix("content-length:") {
                            len = v.trim().parse().unwrap_or(0);
                        }
                    }
                    let mut body = vec![0u8; len];
                    reader.read_exact(&mut body).unwrap();
                    let body: Value = serde_json::from_slice(&body).unwrap_or(Value::Null);
                    let (status, resp) = handler(&method, &target, &body);
                    rec.lock().unwrap().push((method, target, body));
                    let payload = if resp.is_null() { String::new() } else { resp.to_string() };
                    let mut s = stream;
                    let _ = write!(s, "HTTP/1.1 {status} X\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{payload}", payload.len());
                }
            });
            MockServer { url, calls }
        }

        fn paths(&self) -> Vec<String> {
            self.calls.lock().unwrap().iter().map(|(m, p, _)| format!("{m} {p}")).collect()
        }
    }

    fn service(url: &str, cloud: bool) -> Service {
        let store = Arc::new(Store::in_memory().unwrap());
        store.save_settings(&Settings { backend_url: url.into(), cloud_sync: cloud, ..Settings::default() }).unwrap();
        Service::with_scanner(store, "0.1.0-test", Box::new(|| crate::testutil::profile("7.3.3-200.fc44.x86_64")))
    }

    fn backend() -> Handler {
        Arc::new(|method: &str, target: &str, _body: &Value| {
            let path = target.split('?').next().unwrap_or("");
            match (method, path) {
                ("POST", "/api/v1/devices") => (201, json!({"device_id": "dev-1", "token": "secret-token"})),
                ("PUT", "/api/v1/devices/dev-1/profile") => (200, json!({"device_id": "dev-1", "newly_installed": [3]})),
                ("POST", "/api/v1/devices/dev-1/assess") => (202, json!({"id": "job-1", "status": "queued"})),
                ("GET", "/api/v1/jobs/job-1") => (200, json!({"id": "job-1", "status": "succeeded", "result": {"updates": 2}})),
                ("GET", "/api/v1/devices/dev-1/updates") => (200, json!({"items": [{"id": 1}], "total": 1, "manual_checks": [], "discovery": []})),
                ("GET", "/api/v1/devices/dev-1/notifications") if target.contains("undelivered=true") => (200, json!([{"id": 7, "kind": "critical_warning", "title": "t", "body": "b"}])),
                ("GET", "/api/v1/devices/dev-1/notifications") => (200, json!([])),
                ("POST", "/api/v1/devices/dev-1/notifications/ack") => (200, json!({"acknowledged": 1})),
                ("POST", "/api/v1/devices/dev-1/updates/1/mark") => (200, json!({"id": 1, "user_mark": "installed"})),
                ("GET", _) => (200, json!({"items": [], "total": 0})),
                _ => (404, json!({"detail": "not found"})),
            }
        })
    }

    #[test]
    fn cloud_disabled_sends_nothing() {
        let server = MockServer::start(backend());
        let svc = service(&server.url, false);
        let err = svc.sync(false, &|_| {}).unwrap_err();
        assert!(matches!(err, Error::CloudDisabled));
        let out = svc.mark(1, Some("installed".into()), None).unwrap();
        assert!(out.queued);
        assert!(matches!(svc.device_get("updates", &[], true), Err(Error::NotCached(_))));
        assert!(server.paths().is_empty(), "no request may be made while cloud sync is off");
        assert!(svc.store().network_log(10).unwrap().is_empty());
    }

    #[test]
    fn full_sync_registers_assesses_and_delivers_notifications() {
        let server = MockServer::start(backend());
        let svc = service(&server.url, true);
        svc.mark(1, Some("installed".into()), None).unwrap();
        let stages = Mutex::new(Vec::new());
        let report = svc.sync(false, &|p| stages.lock().unwrap().push(p.stage)).unwrap();
        assert!(report.registered_now);
        assert_eq!(report.device_id, "dev-1");
        assert_eq!(report.updates_total, 1);
        assert_eq!(report.marks_pushed, 1);
        assert_eq!(report.new_notifications.len(), 1);
        let paths = server.paths();
        assert_eq!(paths[0], "POST /api/v1/devices");
        assert!(paths.iter().any(|p| p == "POST /api/v1/devices/dev-1/notifications/ack"));
        assert!(stages.lock().unwrap().contains(&"assess".to_string()));

        let calls = server.calls.lock().unwrap().clone();
        let reg = &calls[0].2;
        assert_eq!(reg["platform"], "linux");
        assert!(reg["profile"].get("components").is_some());
        assert!(reg["profile"].get("kernel_modules").is_none(), "full scan must not be uploaded");

        let log = svc.store().network_log(100).unwrap();
        assert_eq!(log.len(), paths.len());
        assert!(log.iter().all(|e| !e.url.contains("secret-token")));

        // A second sync reuses credentials and does not re-show the same notification.
        let report = svc.sync(false, &|_| {}).unwrap();
        assert!(!report.registered_now);
        assert_eq!(report.newly_installed, vec![3]);
        assert!(report.new_notifications.is_empty());
        assert!(svc.status().unwrap().registered);
        assert!(svc.status().unwrap().last_sync_error.is_none());

        let cached = svc.device_get("updates", &[("status".into(), "all".into())], false).unwrap();
        assert!(cached.cached && cached.stale_reason.is_none());
        assert_eq!(cached.value["total"], 1);
    }

    #[test]
    fn offline_reads_fall_back_to_cache_and_marks_queue() {
        let server = MockServer::start(backend());
        let svc = service(&server.url, true);
        svc.sync(false, &|_| {}).unwrap();
        let dead = "http://127.0.0.1:9";
        let mut s = svc.store().settings().unwrap();
        s.backend_url = dead.into();
        svc.store().save_settings(&s).unwrap();
        // Credentials are bound to the backend that issued them.
        assert!(matches!(svc.device_get("updates", &[], true), Err(Error::NotRegistered)));
        let mut creds = svc.store().credentials().unwrap().unwrap();
        creds.backend_url = dead.into();
        svc.store().save_credentials(&creds).unwrap();
        svc.store().cache_put(&cache_key("dev", "updates", &[]), &json!({"total": 5})).unwrap();
        let f = svc.device_get("updates", &[], true).unwrap();
        assert!(f.cached && f.stale_reason.is_some());
        assert_eq!(f.value["total"], 5);
        let m = svc.mark(1, Some("issue_encountered".into()), Some("black screen".into())).unwrap();
        assert!(m.queued);
        assert_eq!(svc.store().pending_marks().unwrap().len(), 1);
    }

    #[test]
    fn resource_allow_list() {
        assert!(device_subpath_allowed("updates/12"));
        assert!(device_subpath_allowed(""));
        assert!(!device_subpath_allowed("updates/../../admin"));
        assert!(!device_subpath_allowed("updates/12/mark"));
        assert!(api_path_allowed("issues/4"));
        assert!(!api_path_allowed("admin/resolutions"));
        let svc = service("http://127.0.0.1:9", true);
        assert!(matches!(svc.device_get("../admin", &[], true), Err(Error::Invalid(_))));
        assert!(matches!(svc.mark(1, Some("uninstall".into()), None), Err(Error::Invalid(_))));
    }

    #[test]
    fn sync_due_respects_settings() {
        let svc = service("http://127.0.0.1:9", false);
        assert!(!svc.sync_due().unwrap());
        let mut s = svc.store().settings().unwrap();
        s.cloud_sync = true;
        svc.store().save_settings(&s).unwrap();
        assert!(svc.sync_due().unwrap());
        svc.store().set_meta("last_sync_at", &Utc::now().to_rfc3339()).unwrap();
        assert!(!svc.sync_due().unwrap());
        // A failed attempt blocks automatic retries for a while.
        svc.store().set_meta::<Option<String>>("last_sync_at", &None).unwrap();
        let _ = svc.sync(false, &|_| {});
        assert!(svc.status().unwrap().last_sync_error.is_some());
        assert!(!svc.sync_due().unwrap());
    }
}
