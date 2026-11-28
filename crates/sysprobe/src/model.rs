use chrono::{DateTime, Utc};
use serde::{Deserialize, Serialize};

pub const PROFILE_SCHEMA_VERSION: u32 = 1;

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum Platform {
    Linux,
    Windows,
    Other,
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq, Hash, PartialOrd, Ord)]
#[serde(rename_all = "snake_case")]
pub enum ComponentCategory {
    Gpu,
    Wifi,
    Bluetooth,
    Ethernet,
    Chipset,
    Audio,
    Storage,
    Other,
}

#[derive(Debug, Clone, Copy, Default, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum Bus {
    Pci,
    Usb,
    Platform,
    #[default]
    Unknown,
}

#[derive(Debug, Clone, Default, Serialize, Deserialize, PartialEq)]
pub struct OsInfo {
    /// "linux" | "windows" | "other"
    pub family: String,
    /// Human readable name, e.g. "Fedora Linux 44 (KDE Plasma Desktop Edition)" or "Microsoft Windows 11 Pro".
    pub name: Option<String>,
    /// Distribution ID (`fedora`, `ubuntu`, ...) on Linux; `windows` on Windows.
    pub distro_id: Option<String>,
    pub distro_like: Vec<String>,
    /// Distribution version (`44`, `24.04`) or Windows kernel version (`10.0.26100`).
    pub version: Option<String>,
    pub version_codename: Option<String>,
    /// Windows feature version, e.g. `24H2`.
    pub display_version: Option<String>,
    /// Full build including UBR on Windows, e.g. `10.0.26100.2314`.
    pub build: Option<String>,
    pub edition: Option<String>,
    pub kernel_version: Option<String>,
    pub architecture: String,
}

#[derive(Debug, Clone, Default, Serialize, Deserialize, PartialEq)]
pub struct MachineInfo {
    pub manufacturer: Option<String>,
    pub model: Option<String>,
    pub family: Option<String>,
    pub product_version: Option<String>,
    pub board_vendor: Option<String>,
    pub board_name: Option<String>,
    pub sku: Option<String>,
}

#[derive(Debug, Clone, Default, Serialize, Deserialize, PartialEq)]
pub struct FirmwareDevice {
    pub name: String,
    pub vendor: Option<String>,
    pub version: Option<String>,
    pub plugin: Option<String>,
}

#[derive(Debug, Clone, Default, Serialize, Deserialize, PartialEq)]
pub struct FirmwareUpdateHint {
    pub device_name: String,
    pub vendor: Option<String>,
    pub current_version: Option<String>,
    pub available_version: String,
    pub summary: Option<String>,
    pub release_date: Option<String>,
    pub details_url: Option<String>,
    pub source: String,
}

#[derive(Debug, Clone, Default, Serialize, Deserialize, PartialEq)]
pub struct FirmwareInfo {
    pub bios_vendor: Option<String>,
    pub bios_version: Option<String>,
    pub bios_date: Option<String>,
    pub devices: Vec<FirmwareDevice>,
    pub available_updates: Vec<FirmwareUpdateHint>,
}

#[derive(Debug, Clone, Default, Serialize, Deserialize, PartialEq)]
pub struct CpuInfo {
    pub vendor: Option<String>,
    pub model: Option<String>,
    pub cores: Option<u32>,
    pub threads: Option<u32>,
    pub microcode: Option<String>,
}

#[derive(Debug, Clone, Default, Serialize, Deserialize, PartialEq)]
pub struct DriverInfo {
    /// Kernel module (Linux) or INF / service name (Windows).
    pub name: Option<String>,
    /// Version exactly as reported by the OS.
    pub version: Option<String>,
    /// Vendor-facing version when it differs from the OS one (e.g. NVIDIA `566.36`).
    pub normalized_version: Option<String>,
    pub provider: Option<String>,
    pub date: Option<String>,
    /// True when the driver ships inside the Linux kernel tree (version == kernel version).
    pub in_tree: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct HardwareComponent {
    /// Stable, non-identifying key (bus address or hardware ID without instance suffix).
    pub key: String,
    pub category: ComponentCategory,
    pub bus: Bus,
    pub vendor_name: Option<String>,
    pub product_name: Option<String>,
    /// Lower-case 4 hex digits.
    pub vendor_id: Option<String>,
    pub device_id: Option<String>,
    pub subsystem_vendor_id: Option<String>,
    pub subsystem_device_id: Option<String>,
    pub revision: Option<String>,
    pub class_code: Option<String>,
    pub driver: Option<DriverInfo>,
}

#[derive(Debug, Clone, Default, Serialize, Deserialize, PartialEq)]
pub struct KernelModule {
    pub name: String,
    pub version: Option<String>,
}

#[derive(Debug, Clone, Default, Serialize, Deserialize, PartialEq)]
pub struct DkmsEntry {
    pub module: String,
    pub version: String,
    pub kernel: Option<String>,
    pub arch: Option<String>,
    pub status: String,
}

#[derive(Debug, Clone, Default, Serialize, Deserialize, PartialEq)]
pub struct PackageInfo {
    pub name: String,
    pub version: String,
    pub arch: Option<String>,
    pub manager: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct ScanWarning {
    pub probe: String,
    pub message: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct SystemProfile {
    pub schema_version: u32,
    pub scanned_at: DateTime<Utc>,
    pub scan_duration_ms: u64,
    pub platform: Platform,
    pub os: OsInfo,
    pub machine: MachineInfo,
    pub firmware: FirmwareInfo,
    pub cpu: Option<CpuInfo>,
    pub components: Vec<HardwareComponent>,
    pub kernel_modules: Vec<KernelModule>,
    pub dkms: Vec<DkmsEntry>,
    pub packages: Vec<PackageInfo>,
    pub warnings: Vec<ScanWarning>,
}

impl SystemProfile {
    pub fn components_of(&self, category: ComponentCategory) -> impl Iterator<Item = &HardwareComponent> {
        self.components.iter().filter(move |c| c.category == category)
    }
}

/// Accumulates non-fatal problems while probing.
#[derive(Debug, Default)]
pub struct Warnings(pub Vec<ScanWarning>);

impl Warnings {
    pub fn push(&mut self, probe: &str, message: impl Into<String>) {
        let message = message.into();
        log::debug!("scan warning [{probe}]: {message}");
        self.0.push(ScanWarning { probe: probe.to_string(), message });
    }
}
