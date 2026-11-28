//! Core of the UpdateGuard desktop app, independent of the GUI toolkit.
//!
//! * [`store::Store`] — local SQLite database (scans, settings, cached assessments,
//!   network activity log, queued user marks). Detailed hardware profiles never leave it.
//! * [`api::ApiClient`] — HTTPS client for the backend; every request is logged locally.
//! * [`service::Service`] — scan, sync and cached data access used by the UI commands.

pub mod api;
pub mod error;
pub mod service;
pub mod store;

#[cfg(test)]
mod testutil;

pub use error::{Error, ErrorPayload, Result};
pub use service::{Service, SyncProgress, SyncReport};
pub use store::{Settings, Store};
