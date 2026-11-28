//! Development-only HTTP bridge: serves the desktop commands on 127.0.0.1 so the React UI
//! can be developed and tested in a regular browser against the real local store,
//! scanner and backend. Not part of any shipped build.
//!
//!     cargo run -p ug-client --example devbridge -- [--port 1430] [--db PATH]
//!     VITE_UG_DEV_BRIDGE=http://127.0.0.1:1430 npm run dev    (in apps/desktop)

use std::collections::BTreeMap;
use std::io::{BufRead, BufReader, Read, Write};
use std::net::{TcpListener, TcpStream};
use std::path::PathBuf;
use std::sync::Arc;

use serde_json::{json, Value};
use ugclient::{Error, ErrorPayload, Service, Settings, Store};

const ALLOWED_ORIGIN: &str = "http://localhost:1420";

fn default_db() -> PathBuf {
    let base = std::env::var_os("XDG_DATA_HOME").map(PathBuf::from).unwrap_or_else(|| PathBuf::from(std::env::var("HOME").unwrap_or_default()).join(".local/share"));
    base.join("io.updateguard.desktop/updateguard.db")
}

fn to<T: serde::Serialize>(r: ugclient::Result<T>) -> Result<Value, Error> {
    r.and_then(|v| Ok(serde_json::to_value(v)?))
}

fn query(a: &Value) -> Vec<(String, String)> {
    a.get("queryParams")
        .and_then(|q| serde_json::from_value::<BTreeMap<String, String>>(q.clone()).ok())
        .unwrap_or_default()
        .into_iter()
        .filter(|(_, v)| !v.is_empty())
        .collect()
}

fn handle(svc: &Service, cmd: &str, a: &Value) -> Result<Value, Error> {
    let s = |k: &str| a.get(k).and_then(Value::as_str).unwrap_or_default().to_string();
    let b = |k: &str| a.get(k).and_then(Value::as_bool).unwrap_or(false);
    let n = |k: &str, d: i64| a.get(k).and_then(Value::as_i64).unwrap_or(d);
    match cmd {
        "get_status" => to(svc.status()),
        "run_scan" => to(svc.scan()),
        "get_latest_scan" => to(svc.store().latest_scan().map(|o| o.map(|(id, p)| json!({ "id": id, "matching": sysprobe::to_matching_profile(&p), "profile": p })))),
        "list_scans" => to(svc.store().scans(n("limit", 50))),
        "get_scan" => to(svc.store().scan(n("id", 0))),
        "list_changes" => to(svc.store().changes(n("limit", 100))),
        "upload_preview" => svc.upload_preview(),
        "get_settings" => to(svc.store().settings()),
        "save_settings" => {
            let mut st: Settings = serde_json::from_value(a.get("settings").cloned().unwrap_or_default())?;
            st.backend_url = st.backend_url.trim().trim_end_matches('/').to_string();
            st.validate().map_err(Error::Invalid)?;
            svc.store().save_settings(&st)?;
            to(Ok(st))
        }
        "sync_now" => to(svc.sync(b("force"), &|p| eprintln!("[sync] {}: {}", p.stage, p.message))),
        "device_get" => to(svc.device_get(&s("sub"), &query(a), b("refresh"))),
        "api_get" => to(svc.api_get(&s("path"), &query(a), b("refresh"))),
        "mark_update" => to(svc.mark(n("id", 0), a.get("mark").and_then(Value::as_str).map(String::from), a.get("note").and_then(Value::as_str).map(String::from))),
        "save_notification_prefs" => svc.put_notification_prefs(a.get("prefs").unwrap_or(&Value::Null)),
        "network_log" => to(svc.store().network_log(n("limit", 200))),
        "clear_network_log" => to(svc.store().clear_network_log()),
        "forget_device" => to(svc.forget_device(b("localOnly"))),
        "open_external" => {
            eprintln!("[open] {}", s("url"));
            Ok(Value::Null)
        }
        other => Err(Error::Invalid(format!("unknown command {other}"))),
    }
}

fn respond(stream: &mut TcpStream, status: u16, body: &str) {
    let _ = write!(
        stream,
        "HTTP/1.1 {status} X\r\nContent-Type: application/json\r\nContent-Length: {}\r\nAccess-Control-Allow-Origin: {ALLOWED_ORIGIN}\r\nAccess-Control-Allow-Methods: POST, OPTIONS\r\nAccess-Control-Allow-Headers: Content-Type\r\nConnection: close\r\n\r\n{body}",
        body.len()
    );
}

fn serve(svc: Arc<Service>, mut stream: TcpStream) {
    let mut reader = BufReader::new(stream.try_clone().expect("clone stream"));
    let mut line = String::new();
    if reader.read_line(&mut line).is_err() {
        return;
    }
    let mut parts = line.split_whitespace();
    let method = parts.next().unwrap_or("").to_string();
    let path = parts.next().unwrap_or("").to_string();
    let (mut len, mut origin) = (0usize, String::new());
    loop {
        let mut h = String::new();
        if reader.read_line(&mut h).is_err() || h == "\r\n" || h.is_empty() {
            break;
        }
        let lower = h.to_ascii_lowercase();
        if let Some(v) = lower.strip_prefix("content-length:") {
            len = v.trim().parse().unwrap_or(0);
        } else if let Some(v) = lower.strip_prefix("origin:") {
            origin = v.trim().to_string();
        }
    }
    if method == "OPTIONS" {
        return respond(&mut stream, 204, "");
    }
    if !origin.is_empty() && origin != ALLOWED_ORIGIN {
        return respond(&mut stream, 403, r#"{"code":"invalid","message":"origin not allowed"}"#);
    }
    let mut body = vec![0u8; len.min(1 << 20)];
    if reader.read_exact(&mut body).is_err() {
        return;
    }
    let args: Value = serde_json::from_slice(&body).unwrap_or(Value::Null);
    let Some(cmd) = path.strip_prefix("/invoke/") else {
        return respond(&mut stream, 404, r#"{"code":"invalid","message":"not found"}"#);
    };
    match handle(&svc, cmd, &args) {
        Ok(v) => respond(&mut stream, 200, &v.to_string()),
        Err(e) => respond(&mut stream, 400, &serde_json::to_string(&ErrorPayload::from(&e)).unwrap_or_default()),
    }
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let flag = |name: &str| args.iter().position(|a| a == name).and_then(|i| args.get(i + 1)).cloned();
    let port = flag("--port").unwrap_or_else(|| "1430".into());
    let db = flag("--db").map(PathBuf::from).unwrap_or_else(default_db);
    let store = Arc::new(Store::open(&db).expect("open local store"));
    let svc = Arc::new(Service::new(store, concat!(env!("CARGO_PKG_VERSION"), "-devbridge")));
    let listener = TcpListener::bind(format!("127.0.0.1:{port}")).expect("bind");
    eprintln!("devbridge on http://127.0.0.1:{port} using {}", db.display());
    for stream in listener.incoming().flatten() {
        let svc = svc.clone();
        std::thread::spawn(move || serve(svc, stream));
    }
}
