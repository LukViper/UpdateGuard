use serde::Serialize;

#[derive(Debug, thiserror::Error)]
pub enum Error {
    #[error("cloud analysis is disabled in Settings; no data was sent")]
    CloudDisabled,
    #[error("no scan has been run yet")]
    NoScan,
    #[error("this device is not registered with the analysis service yet; run a sync first")]
    NotRegistered,
    #[error("not available offline: {0}")]
    NotCached(String),
    #[error("backend returned HTTP {status}: {message}")]
    Http { status: u16, message: String },
    #[error("could not reach the analysis service: {0}")]
    Network(String),
    #[error("invalid request: {0}")]
    Invalid(String),
    #[error("local database error: {0}")]
    Db(#[from] rusqlite::Error),
    #[error("serialization error: {0}")]
    Json(#[from] serde_json::Error),
    #[error("assessment job failed: {0}")]
    Job(String),
}

pub type Result<T> = std::result::Result<T, Error>;

impl Error {
    pub fn code(&self) -> &'static str {
        match self {
            Error::CloudDisabled => "cloud_disabled",
            Error::NoScan => "no_scan",
            Error::NotRegistered => "not_registered",
            Error::NotCached(_) => "not_cached",
            Error::Http { .. } => "http",
            Error::Network(_) => "network",
            Error::Invalid(_) => "invalid",
            Error::Db(_) => "db",
            Error::Json(_) => "json",
            Error::Job(_) => "job",
        }
    }
}

/// Shape sent to the frontend for failed commands.
#[derive(Debug, Serialize)]
pub struct ErrorPayload {
    pub code: &'static str,
    pub message: String,
}

impl From<&Error> for ErrorPayload {
    fn from(e: &Error) -> Self {
        ErrorPayload { code: e.code(), message: e.to_string() }
    }
}
