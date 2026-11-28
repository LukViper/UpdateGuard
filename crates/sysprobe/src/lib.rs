//! UpdateGuard system probe: read-only detection of hardware, OS, drivers and firmware.
//!
//! The probe never modifies the system, never installs anything and never requests
//! elevated privileges. Missing tools or permissions produce `ScanWarning`s.

pub mod cmd;
pub mod diff;
pub mod ids;
pub mod linux;
pub mod matching;
pub mod model;
pub mod util;
pub mod windows;

pub use diff::{diff_profiles, ChangeKind, VersionChange};
pub use matching::{to_matching_profile, MatchingProfile};
pub use model::*;

use cmd::{CommandRunner, SystemRunner};

/// Scans the current machine.
pub fn scan() -> SystemProfile {
    scan_with(&SystemRunner)
}

pub fn scan_with(runner: &dyn CommandRunner) -> SystemProfile {
    if cfg!(target_os = "linux") {
        linux::LinuxProbe::new("/", runner).scan()
    } else if cfg!(target_os = "windows") {
        windows::WindowsProbe::new(runner).scan()
    } else {
        SystemProfile {
            schema_version: PROFILE_SCHEMA_VERSION,
            scanned_at: chrono::Utc::now(),
            scan_duration_ms: 0,
            platform: Platform::Other,
            os: OsInfo { family: "other".into(), architecture: std::env::consts::ARCH.into(), ..Default::default() },
            machine: MachineInfo::default(),
            firmware: FirmwareInfo::default(),
            cpu: None,
            components: Vec::new(),
            kernel_modules: Vec::new(),
            dkms: Vec::new(),
            packages: Vec::new(),
            warnings: vec![ScanWarning {
                probe: "platform".into(),
                message: format!("{} is not supported; only Windows and Linux are", std::env::consts::OS),
            }],
        }
    }
}
