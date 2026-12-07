//! Tauri shell: exposes `ug-client` operations as commands, runs the background
//! sync loop and turns backend notifications into desktop notifications.

mod commands;

use std::sync::Arc;
use std::time::Duration;

use tauri::{AppHandle, Emitter, Manager};
use tauri_plugin_notification::NotificationExt;
use ugclient::{Service, Store, SyncReport};

pub struct AppState {
    pub svc: Arc<Service>,
}

const LOOP_TICK: Duration = Duration::from_secs(60);
const STARTUP_SCAN_MAX_AGE_HOURS: i64 = 12;

pub(crate) fn deliver_notifications(app: &AppHandle, svc: &Service, report: &SyncReport) {
    let enabled = svc.store().settings().map(|s| s.desktop_notifications).unwrap_or(true);
    if !enabled {
        return;
    }
    for n in &report.new_notifications {
        let title = n["title"].as_str().unwrap_or("UpdateGuard");
        let body = n["body"].as_str().unwrap_or("");
        if let Err(e) = app.notification().builder().title(title).body(body).show() {
            log::warn!("could not show notification: {e}");
        }
    }
}

pub(crate) fn run_sync(app: &AppHandle, svc: &Service, force: bool) -> ugclient::Result<SyncReport> {
    let emitter = app.clone();
    let result = svc.sync(force, &|p| {
        let _ = emitter.emit("sync-progress", &p);
    });
    match &result {
        Ok(report) => {
            deliver_notifications(app, svc, report);
            let _ = app.emit("sync-finished", serde_json::json!({ "ok": true, "report": report }));
        }
        Err(e) => {
            let _ = app.emit("sync-finished", serde_json::json!({ "ok": false, "error": ugclient::ErrorPayload::from(e) }));
        }
    }
    result
}

fn background_loop(app: AppHandle, svc: Arc<Service>) {
    // A local scan on startup keeps "My System" current without any network access.
    let stale = match svc.store().scans(1) {
        Ok(list) => list.first().and_then(|s| chrono_age_hours(&s.scanned_at)).is_none_or(|h| h >= STARTUP_SCAN_MAX_AGE_HOURS),
        Err(_) => true,
    };
    if stale {
        match svc.scan() {
            Ok(r) => {
                let _ = app.emit("scan-finished", serde_json::json!({ "id": r.id, "changes": r.changes }));
            }
            Err(e) => log::warn!("startup scan failed: {e}"),
        }
    }
    loop {
        match svc.sync_due() {
            Ok(true) => {
                log::info!("automatic sync starting");
                if let Err(e) = run_sync(&app, &svc, false) {
                    log::warn!("automatic sync failed: {e}");
                }
            }
            Ok(false) => {}
            Err(e) => log::warn!("could not evaluate sync schedule: {e}"),
        }
        std::thread::sleep(LOOP_TICK);
    }
}

fn chrono_age_hours(rfc3339: &str) -> Option<i64> {
    let t = chrono::DateTime::parse_from_rfc3339(rfc3339).ok()?;
    Some((chrono::Utc::now() - t.with_timezone(&chrono::Utc)).num_hours())
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    env_logger::Builder::from_env(env_logger::Env::default().default_filter_or("info")).init();
    tauri::Builder::default()
        .plugin(tauri_plugin_notification::init())
        .plugin(tauri_plugin_opener::init())
        .setup(|app| {
            let dir = app.path().app_data_dir()?;
            let store = Arc::new(Store::open(&dir.join("updateguard.db"))?);
            let svc = Arc::new(Service::new(store, env!("CARGO_PKG_VERSION")));
            app.manage(AppState { svc: svc.clone() });
            // Windows toast notifications require an explicit permission grant.
            if let Err(e) = app.notification().request_permission() {
                log::warn!("notification permission request failed: {e}");
            }
            let handle = app.handle().clone();
            std::thread::Builder::new().name("ug-background".into()).spawn(move || background_loop(handle, svc))?;
            log::info!("local data stored in {}", dir.display());
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            commands::get_status,
            commands::run_scan,
            commands::get_latest_scan,
            commands::list_scans,
            commands::get_scan,
            commands::list_changes,
            commands::upload_preview,
            commands::get_settings,
            commands::save_settings,
            commands::sync_now,
            commands::device_get,
            commands::api_get,
            commands::mark_update,
            commands::save_notification_prefs,
            commands::network_log,
            commands::clear_network_log,
            commands::forget_device,
            commands::open_external,
        ])
        .run(tauri::generate_context!())
        .expect("error while running UpdateGuard");
}
