//! Commands invoked by the React UI. Blocking work runs on the blocking thread pool.

use std::collections::BTreeMap;
use std::sync::Arc;

use serde::Serialize;
use serde_json::Value;
use sysprobe::{MatchingProfile, SystemProfile};
use tauri::{AppHandle, State};
use tauri_plugin_opener::OpenerExt;
use ugclient::service::{AppStatus, Fetched, MarkOutcome, ScanResult};
use ugclient::store::{NetworkEntry, ScanSummary, StoredChange};
use ugclient::{Error, ErrorPayload, Service, Settings, SyncReport};

use crate::AppState;

type CmdResult<T> = Result<T, ErrorPayload>;

async fn blocking<T, F>(svc: &Arc<Service>, f: F) -> CmdResult<T>
where
    T: Send + 'static,
    F: FnOnce(&Service) -> ugclient::Result<T> + Send + 'static,
{
    let svc = svc.clone();
    tauri::async_runtime::spawn_blocking(move || f(&svc))
        .await
        .map_err(|e| ErrorPayload { code: "internal", message: e.to_string() })?
        .map_err(|e| ErrorPayload::from(&e))
}

fn query(q: Option<BTreeMap<String, String>>) -> Vec<(String, String)> {
    q.unwrap_or_default().into_iter().filter(|(_, v)| !v.is_empty()).collect()
}

#[derive(Serialize)]
pub struct LatestScan {
    id: i64,
    profile: SystemProfile,
    matching: MatchingProfile,
}

#[tauri::command]
pub async fn get_status(state: State<'_, AppState>) -> CmdResult<AppStatus> {
    blocking(&state.svc, |s| s.status()).await
}

#[tauri::command]
pub async fn run_scan(state: State<'_, AppState>) -> CmdResult<ScanResult> {
    blocking(&state.svc, |s| s.scan()).await
}

#[tauri::command]
pub async fn get_latest_scan(state: State<'_, AppState>) -> CmdResult<Option<LatestScan>> {
    blocking(&state.svc, |s| {
        Ok(s.store().latest_scan()?.map(|(id, profile)| {
            let matching = sysprobe::to_matching_profile(&profile);
            LatestScan { id, profile, matching }
        }))
    })
    .await
}

#[tauri::command]
pub async fn list_scans(state: State<'_, AppState>, limit: Option<i64>) -> CmdResult<Vec<ScanSummary>> {
    blocking(&state.svc, move |s| s.store().scans(limit.unwrap_or(50).clamp(1, 200))).await
}

#[tauri::command]
pub async fn get_scan(state: State<'_, AppState>, id: i64) -> CmdResult<Option<SystemProfile>> {
    blocking(&state.svc, move |s| s.store().scan(id)).await
}

#[tauri::command]
pub async fn list_changes(state: State<'_, AppState>, limit: Option<i64>) -> CmdResult<Vec<StoredChange>> {
    blocking(&state.svc, move |s| s.store().changes(limit.unwrap_or(100).clamp(1, 1000))).await
}

#[tauri::command]
pub async fn upload_preview(state: State<'_, AppState>) -> CmdResult<Value> {
    blocking(&state.svc, |s| s.upload_preview()).await
}

#[tauri::command]
pub async fn get_settings(state: State<'_, AppState>) -> CmdResult<Settings> {
    blocking(&state.svc, |s| s.store().settings()).await
}

#[tauri::command]
pub async fn save_settings(state: State<'_, AppState>, settings: Settings) -> CmdResult<Settings> {
    blocking(&state.svc, move |s| {
        let mut settings = settings;
        settings.backend_url = settings.backend_url.trim().trim_end_matches('/').to_string();
        settings.validate().map_err(Error::Invalid)?;
        s.store().save_settings(&settings)?;
        Ok(settings)
    })
    .await
}

#[tauri::command]
pub async fn sync_now(app: AppHandle, state: State<'_, AppState>, force: Option<bool>) -> CmdResult<SyncReport> {
    let force = force.unwrap_or(false);
    blocking(&state.svc, move |s| crate::run_sync(&app, s, force)).await
}

#[tauri::command]
pub async fn device_get(state: State<'_, AppState>, sub: String, query_params: Option<BTreeMap<String, String>>, refresh: Option<bool>) -> CmdResult<Fetched> {
    let q = query(query_params);
    blocking(&state.svc, move |s| s.device_get(&sub, &q, refresh.unwrap_or(false))).await
}

#[tauri::command]
pub async fn api_get(state: State<'_, AppState>, path: String, query_params: Option<BTreeMap<String, String>>, refresh: Option<bool>) -> CmdResult<Fetched> {
    let q = query(query_params);
    blocking(&state.svc, move |s| s.api_get(&path, &q, refresh.unwrap_or(false))).await
}

#[tauri::command]
pub async fn mark_update(state: State<'_, AppState>, id: i64, mark: Option<String>, note: Option<String>) -> CmdResult<MarkOutcome> {
    blocking(&state.svc, move |s| s.mark(id, mark, note.filter(|n| !n.trim().is_empty()))).await
}

#[tauri::command]
pub async fn save_notification_prefs(state: State<'_, AppState>, prefs: Value) -> CmdResult<Value> {
    blocking(&state.svc, move |s| s.put_notification_prefs(&prefs)).await
}

#[tauri::command]
pub async fn network_log(state: State<'_, AppState>, limit: Option<i64>) -> CmdResult<Vec<NetworkEntry>> {
    blocking(&state.svc, move |s| s.store().network_log(limit.unwrap_or(200).clamp(1, 2000))).await
}

#[tauri::command]
pub async fn clear_network_log(state: State<'_, AppState>) -> CmdResult<()> {
    blocking(&state.svc, |s| s.store().clear_network_log()).await
}

#[tauri::command]
pub async fn forget_device(state: State<'_, AppState>, local_only: Option<bool>) -> CmdResult<()> {
    let local_only = local_only.unwrap_or(false);
    blocking(&state.svc, move |s| s.forget_device(local_only)).await
}

/// Opens vendor pages and release notes in the system browser. Only web links and the
/// Windows Update settings page are allowed; nothing is downloaded or executed.
#[tauri::command]
pub async fn open_external(app: AppHandle, url: String) -> CmdResult<()> {
    let ok = url == "ms-settings:windowsupdate"
        || url::Url::parse(&url).map(|u| matches!(u.scheme(), "https" | "http")).unwrap_or(false);
    if !ok {
        return Err(ErrorPayload { code: "invalid", message: "only web links can be opened".into() });
    }
    app.opener().open_url(url, None::<&str>).map_err(|e| ErrorPayload { code: "internal", message: e.to_string() })
}
