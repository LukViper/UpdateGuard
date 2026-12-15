//! Blocking HTTP client for the UpdateGuard backend.
//!
//! Every request (success or failure) is recorded in the local network log together with
//! a human-readable purpose, so users can see exactly what the app sent and when.

use std::sync::Arc;
use std::time::{Duration, Instant};

use reqwest::blocking::Client;
use reqwest::Method;
use serde::Serialize;
use serde_json::Value;

use crate::error::{Error, Result};
use crate::store::Store;

const USER_AGENT: &str = concat!("UpdateGuard-Desktop/", env!("CARGO_PKG_VERSION"));

pub struct ApiClient {
    base: url::Url,
    token: Option<String>,
    http: Client,
    store: Arc<Store>,
}

impl ApiClient {
    pub fn new(base_url: &str, token: Option<String>, store: Arc<Store>) -> Result<ApiClient> {
        let mut base = url::Url::parse(base_url).map_err(|e| Error::Invalid(format!("backend URL: {e}")))?;
        if !base.path().ends_with('/') {
            let p = format!("{}/", base.path());
            base.set_path(&p);
        }
        let http = Client::builder()
            .user_agent(USER_AGENT)
            // Free-tier hosts (e.g. Render) can take ~30–60s to wake after idle.
            .connect_timeout(Duration::from_secs(60))
            .timeout(Duration::from_secs(120))
            .build()
            .map_err(|e| Error::Network(e.to_string()))?;
        Ok(ApiClient { base, token, http, store })
    }

    pub fn with_token(mut self, token: String) -> Self {
        self.token = Some(token);
        self
    }

    fn url(&self, path: &str, query: &[(String, String)]) -> Result<url::Url> {
        let mut u = self.base.join(path.trim_start_matches('/')).map_err(|e| Error::Invalid(e.to_string()))?;
        if !query.is_empty() {
            let mut q = u.query_pairs_mut();
            for (k, v) in query {
                q.append_pair(k, v);
            }
        }
        Ok(u)
    }

    pub fn request(&self, method: Method, path: &str, query: &[(String, String)], body: Option<&Value>, purpose: &str) -> Result<Value> {
        let url = self.url(path, query)?;
        let body_bytes = match body {
            Some(b) => serde_json::to_vec(b)?,
            None => Vec::new(),
        };
        let mut req = self.http.request(method.clone(), url.clone()).header("Accept", "application/json");
        if let Some(t) = &self.token {
            req = req.bearer_auth(t);
        }
        if body.is_some() {
            req = req.header("Content-Type", "application/json").body(body_bytes.clone());
        }
        let started = Instant::now();
        let log = |status: Option<u16>, received: usize, err: Option<&str>| {
            let _ = self.store.log_request(method.as_str(), url.as_str(), purpose, status, body_bytes.len(), received, started.elapsed().as_millis(), err);
        };
        let resp = match req.send() {
            Ok(r) => r,
            Err(e) => {
                let msg = if e.is_timeout() { "request timed out".to_string() } else { e.to_string() };
                log(None, 0, Some(&msg));
                return Err(Error::Network(msg));
            }
        };
        let status = resp.status();
        let bytes = match resp.bytes() {
            Ok(b) => b,
            Err(e) => {
                log(Some(status.as_u16()), 0, Some(&e.to_string()));
                return Err(Error::Network(e.to_string()));
            }
        };
        if !status.is_success() {
            let message = serde_json::from_slice::<Value>(&bytes)
                .ok()
                .and_then(|v| v.get("detail").map(|d| if let Some(s) = d.as_str() { s.to_string() } else { d.to_string() }))
                .unwrap_or_else(|| status.canonical_reason().unwrap_or("error").to_string());
            log(Some(status.as_u16()), bytes.len(), Some(&message));
            return Err(Error::Http { status: status.as_u16(), message });
        }
        log(Some(status.as_u16()), bytes.len(), None);
        if bytes.is_empty() {
            return Ok(Value::Null);
        }
        Ok(serde_json::from_slice(&bytes)?)
    }

    pub fn get(&self, path: &str, query: &[(String, String)], purpose: &str) -> Result<Value> {
        self.request(Method::GET, path, query, None, purpose)
    }

    pub fn send<T: Serialize>(&self, method: Method, path: &str, body: &T, purpose: &str) -> Result<Value> {
        let v = serde_json::to_value(body)?;
        self.request(method, path, &[], Some(&v), purpose)
    }

    pub fn delete(&self, path: &str, purpose: &str) -> Result<Value> {
        self.request(Method::DELETE, path, &[], None, purpose)
    }
}
