//! Windows detection via a single read-only PowerShell/CIM query emitting JSON.
//!
//! The parser is platform-independent so it is unit-tested on any host.
//! The live probe runs the script with `-EncodedCommand` (UTF-16LE base64) so
//! Windows PowerShell 5.1 and PowerShell 7 both receive a stable, encoding-safe
//! payload without a console window or a temp file.

use std::time::Duration;

use base64::Engine;
use serde::Deserialize;
use serde_json::Value;

use crate::cmd::{CommandError, CommandRunner};
use crate::model::*;
use crate::util::{clean, clean_opt, hex_id, nvidia_windows_to_public};

const PS_TIMEOUT: Duration = Duration::from_secs(90);

/// Read-only CIM/registry queries. Dates are pre-formatted to avoid PowerShell 5.1's
/// `/Date(...)/` serialisation. No serial numbers, user names or host names are selected.
/// Output is forced to UTF-8 so Rust can decode the pipe reliably on Windows.
pub const POWERSHELL_SCRIPT: &str = r#"
$ErrorActionPreference = 'SilentlyContinue'
$OutputEncoding = [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$fmt = { param($d) if ($d) { ([datetime]$d).ToString('yyyy-MM-dd') } else { $null } }
$cs = Get-CimInstance Win32_ComputerSystem | Select-Object Manufacturer, Model, SystemFamily, SystemSKUNumber
$os = Get-CimInstance Win32_OperatingSystem | Select-Object Caption, Version, BuildNumber, OSArchitecture
$cv = Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion' | Select-Object DisplayVersion, ReleaseId, UBR, EditionID, CurrentBuild, ProductName
$bios = Get-CimInstance Win32_BIOS | Select-Object Manufacturer, SMBIOSBIOSVersion, @{n='ReleaseDate';e={ & $fmt $_.ReleaseDate }}
$board = Get-CimInstance Win32_BaseBoard | Select-Object Manufacturer, Product
$cpu = @(Get-CimInstance Win32_Processor | Select-Object Name, Manufacturer, NumberOfCores, NumberOfLogicalProcessors)
$video = @(Get-CimInstance Win32_VideoController | Select-Object Name, PNPDeviceID, DriverVersion, @{n='DriverDate';e={ & $fmt $_.DriverDate }}, AdapterCompatibility)
$classes = @('DISPLAY','NET','BLUETOOTH','SYSTEM','MEDIA','HDC','SCSIADAPTER','FIRMWARE')
$drivers = @(Get-CimInstance Win32_PnPSignedDriver | Where-Object { $classes -contains $_.DeviceClass } | Select-Object DeviceName, DeviceClass, DriverVersion, DriverProviderName, @{n='DriverDate';e={ & $fmt $_.DriverDate }}, HardWareID, Manufacturer, InfName)
[pscustomobject]@{ computer = $cs; os = $os; cv = $cv; bios = $bios; board = $board; cpu = $cpu; video = $video; drivers = $drivers } | ConvertTo-Json -Depth 4 -Compress
"#;

/// UTF-16LE base64 payload for `powershell.exe -EncodedCommand`.
pub fn encoded_powershell_command() -> String {
    let wide: Vec<u8> = POWERSHELL_SCRIPT.encode_utf16().flat_map(|u| u.to_le_bytes()).collect();
    base64::engine::general_purpose::STANDARD.encode(wide)
}

/// Full command line used for a given shell, matching `SystemRunner` / `MockRunner` keys.
pub fn powershell_command_line(shell: &str) -> String {
    format!("{shell} -NoProfile -NonInteractive -ExecutionPolicy Bypass -EncodedCommand {}", encoded_powershell_command())
}

pub struct WindowsProbe<'a> {
    runner: &'a dyn CommandRunner,
}

impl<'a> WindowsProbe<'a> {
    pub fn new(runner: &'a dyn CommandRunner) -> Self {
        Self { runner }
    }

    pub fn scan(&self) -> SystemProfile {
        let started = std::time::Instant::now();
        let mut w = Warnings::default();
        let encoded = encoded_powershell_command();
        let args = ["-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded.as_str()];
        let mut result = None;
        for shell in ["powershell.exe", "pwsh.exe"] {
            match self.runner.run(shell, &args, PS_TIMEOUT) {
                Ok(out) if out.success() => {
                    result = Some(out.stdout);
                    break;
                }
                Ok(out) => w.push("powershell", format!("{shell} exited with {:?}: {}", out.code, out.stderr.trim())),
                Err(CommandError::NotFound(_)) => continue,
                Err(e) => w.push("powershell", e.to_string()),
            }
        }
        let mut profile = match result {
            Some(json) => parse_windows_cim_json(&json, &mut w),
            None => {
                w.push("powershell", "PowerShell is unavailable; Windows hardware details could not be collected");
                empty_windows_profile()
            }
        };
        profile.warnings = w.0;
        profile.scan_duration_ms = started.elapsed().as_millis() as u64;
        profile
    }
}

fn empty_windows_profile() -> SystemProfile {
    SystemProfile {
        schema_version: PROFILE_SCHEMA_VERSION,
        scanned_at: chrono::Utc::now(),
        scan_duration_ms: 0,
        platform: Platform::Windows,
        os: OsInfo {
            family: "windows".into(),
            distro_id: Some("windows".into()),
            architecture: std::env::consts::ARCH.to_string(),
            ..Default::default()
        },
        machine: MachineInfo::default(),
        firmware: FirmwareInfo::default(),
        cpu: None,
        components: Vec::new(),
        kernel_modules: Vec::new(),
        dkms: Vec::new(),
        packages: Vec::new(),
        warnings: Vec::new(),
    }
}

#[derive(Debug, Deserialize, Default)]
#[serde(default)]
struct CimRoot {
    computer: Option<Value>,
    os: Option<Value>,
    cv: Option<Value>,
    bios: Option<Value>,
    board: Option<Value>,
    cpu: Option<Value>,
    video: Option<Value>,
    drivers: Option<Value>,
}

/// PowerShell serialises single-element arrays as objects; normalise to a list.
fn as_list(v: &Option<Value>) -> Vec<&Value> {
    match v {
        Some(Value::Array(a)) => a.iter().collect(),
        Some(Value::Null) | None => Vec::new(),
        Some(other) => vec![other],
    }
}

fn s(v: &Value, key: &str) -> Option<String> {
    match v.get(key)? {
        Value::String(x) => clean(x),
        Value::Number(n) => Some(n.to_string()),
        _ => None,
    }
}

fn first(v: &Option<Value>) -> Option<&Value> {
    as_list(v).into_iter().next()
}

/// Handles both pre-formatted `yyyy-MM-dd` and legacy `/Date(1700000000000)/` values.
fn date(v: &Value, key: &str) -> Option<String> {
    let raw = s(v, key)?;
    if let Some(ms) = raw.strip_prefix("/Date(").and_then(|r| r.split([')', '+', '-']).next()) {
        let ms: i64 = ms.parse().ok()?;
        return chrono::DateTime::from_timestamp(ms / 1000, 0).map(|d| d.format("%Y-%m-%d").to_string());
    }
    Some(raw.chars().take(10).collect())
}

pub fn parse_windows_cim_json(json: &str, w: &mut Warnings) -> SystemProfile {
    let mut profile = empty_windows_profile();
    // PowerShell sometimes prefixes UTF-8 output with a BOM when redirected.
    let trimmed = json.trim_start_matches('\u{feff}').trim();
    let root: CimRoot = match serde_json::from_str(trimmed) {
        Ok(r) => r,
        Err(e) => {
            w.push("powershell", format!("could not parse CIM output: {e}"));
            return profile;
        }
    };

    if let Some(os) = first(&root.os) {
        profile.os.name = s(os, "Caption");
        profile.os.version = s(os, "Version");
        if let Some(arch) = s(os, "OSArchitecture") {
            profile.os.architecture = normalise_arch(&arch);
        }
    } else {
        w.push("os", "Win32_OperatingSystem returned no data");
    }
    profile.os.build = profile.os.version.clone();
    if let Some(cv) = first(&root.cv) {
        profile.os.display_version = s(cv, "DisplayVersion").or_else(|| s(cv, "ReleaseId"));
        profile.os.edition = s(cv, "EditionID");
        let build = s(cv, "CurrentBuild");
        let ubr = s(cv, "UBR");
        let base = profile.os.version.clone().or_else(|| build.as_ref().map(|b| format!("10.0.{b}")));
        profile.os.build = match (base, ubr) {
            (Some(b), Some(u)) => Some(format!("{b}.{u}")),
            (b, _) => b,
        };
        if profile.os.name.is_none() {
            profile.os.name = s(cv, "ProductName");
        }
    }
    profile.os.kernel_version = profile.os.version.clone();

    if let Some(c) = first(&root.computer) {
        profile.machine.manufacturer = s(c, "Manufacturer");
        profile.machine.model = s(c, "Model");
        profile.machine.family = s(c, "SystemFamily");
        profile.machine.sku = s(c, "SystemSKUNumber");
    }
    if let Some(b) = first(&root.board) {
        profile.machine.board_vendor = s(b, "Manufacturer");
        profile.machine.board_name = s(b, "Product");
    }
    if let Some(b) = first(&root.bios) {
        profile.firmware.bios_vendor = s(b, "Manufacturer");
        profile.firmware.bios_version = s(b, "SMBIOSBIOSVersion");
        profile.firmware.bios_date = date(b, "ReleaseDate");
    }
    if let Some(c) = first(&root.cpu) {
        profile.cpu = Some(CpuInfo {
            vendor: s(c, "Manufacturer"),
            model: s(c, "Name"),
            cores: s(c, "NumberOfCores").and_then(|x| x.parse().ok()),
            threads: s(c, "NumberOfLogicalProcessors").and_then(|x| x.parse().ok()),
            microcode: None,
        });
    }

    let mut components: Vec<HardwareComponent> = Vec::new();
    for d in as_list(&root.drivers) {
        if let Some(c) = component_from_driver(d) {
            if !components.iter().any(|x| x.key == c.key) {
                components.push(c);
            }
        }
    }
    // Win32_VideoController as a fallback when PnP signed driver data is missing.
    if !components.iter().any(|c| c.category == ComponentCategory::Gpu) {
        for v in as_list(&root.video) {
            let ids = s(v, "PNPDeviceID").map(|p| parse_hardware_id(&p)).unwrap_or_default();
            let vendor_name = s(v, "AdapterCompatibility");
            let version = s(v, "DriverVersion");
            components.push(HardwareComponent {
                key: ids.key.clone().unwrap_or_else(|| format!("video:{}", components.len())),
                category: ComponentCategory::Gpu,
                bus: ids.bus,
                vendor_name: normalized_vendor(&vendor_name, &ids.vendor_id),
                product_name: s(v, "Name"),
                vendor_id: ids.vendor_id.clone(),
                device_id: ids.device_id,
                subsystem_vendor_id: ids.subsys_vendor,
                subsystem_device_id: ids.subsys_device,
                revision: ids.revision,
                class_code: None,
                driver: Some(DriverInfo {
                    name: None,
                    normalized_version: normalise_driver_version(ids.vendor_id.as_deref(), version.as_deref()),
                    version,
                    provider: vendor_name,
                    date: date(v, "DriverDate"),
                    in_tree: false,
                }),
            });
        }
    }
    if as_list(&root.drivers).is_empty() {
        w.push("drivers", "Win32_PnPSignedDriver returned no data; driver versions may be incomplete");
    }
    components.sort_by(|a, b| a.category.cmp(&b.category).then(a.key.cmp(&b.key)));
    profile.components = components;
    profile
}

fn normalise_arch(arch: &str) -> String {
    let a = arch.to_ascii_lowercase();
    if a.contains("arm") {
        "aarch64".into()
    } else if a.contains("64") {
        "x86_64".into()
    } else {
        "x86".into()
    }
}

#[derive(Debug, Default, Clone)]
pub struct HardwareIdParts {
    pub key: Option<String>,
    pub bus: Bus,
    pub vendor_id: Option<String>,
    pub device_id: Option<String>,
    pub subsys_vendor: Option<String>,
    pub subsys_device: Option<String>,
    pub revision: Option<String>,
}

/// Parses `PCI\VEN_10DE&DEV_25AD&SUBSYS_16F21043&REV_A1\4&...` or `USB\VID_13D3&PID_3563&REV_0100`.
/// The per-instance suffix is dropped so the key is not a unique machine identifier.
pub fn parse_hardware_id(id: &str) -> HardwareIdParts {
    let upper = id.trim().to_ascii_uppercase();
    let mut segments = upper.split('\\');
    let bus_s = segments.next().unwrap_or("");
    let body = segments.next().unwrap_or("");
    let bus = match bus_s {
        "PCI" => Bus::Pci,
        "USB" => Bus::Usb,
        "ACPI" | "ROOT" | "SWD" | "BTH" | "HDAUDIO" | "INTELAUDIO" => Bus::Platform,
        _ => Bus::Unknown,
    };
    let mut parts = HardwareIdParts { bus, ..Default::default() };
    for token in body.split('&') {
        if let Some(v) = token.strip_prefix("VEN_").or_else(|| token.strip_prefix("VID_")) {
            parts.vendor_id = hex_id(v);
        } else if let Some(v) = token.strip_prefix("DEV_").or_else(|| token.strip_prefix("PID_")) {
            parts.device_id = hex_id(v);
        } else if let Some(v) = token.strip_prefix("SUBSYS_") {
            if v.len() == 8 {
                parts.subsys_device = hex_id(&v[..4]);
                parts.subsys_vendor = hex_id(&v[4..]);
            }
        } else if let Some(v) = token.strip_prefix("REV_") {
            parts.revision = Some(v.to_ascii_lowercase());
        }
    }
    if parts.vendor_id.is_some() || parts.device_id.is_some() {
        parts.key = Some(format!(
            "{}:{}:{}",
            bus_s.to_ascii_lowercase(),
            parts.vendor_id.as_deref().unwrap_or("????"),
            parts.device_id.as_deref().unwrap_or("????")
        ));
    }
    parts
}

fn hardware_ids(d: &Value) -> Vec<String> {
    match d.get("HardWareID") {
        Some(Value::String(x)) => vec![x.clone()],
        Some(Value::Array(a)) => a.iter().filter_map(|x| x.as_str().map(String::from)).collect(),
        _ => Vec::new(),
    }
}

const VIRTUAL_MARKERS: &[&str] = &[
    "wan miniport",
    "virtual",
    "hyper-v",
    "vpn",
    "tap-windows",
    "kernel debug",
    "loopback",
    "bluetooth device (personal area network)",
    "bluetooth device (rfcomm",
    "microsoft bluetooth",
    "bluetooth le enumerator",
    "teredo",
    "6to4",
    "isatap",
];

const CHIPSET_MARKERS: &[&str] = &[
    "management engine",
    "smbus",
    "lpc",
    "chipset",
    "host bridge",
    "serial io",
    "gpio",
    "psp",
    "dynamic tuning",
    "dynamic platform",
    "thermal",
    "pci express root",
];

fn component_from_driver(d: &Value) -> Option<HardwareComponent> {
    let class = s(d, "DeviceClass")?.to_ascii_uppercase();
    let name = s(d, "DeviceName");
    let lname = name.clone().unwrap_or_default().to_ascii_lowercase();
    let hwid = hardware_ids(d).into_iter().next().unwrap_or_default();
    let ids = parse_hardware_id(&hwid);
    let physical = matches!(ids.bus, Bus::Pci | Bus::Usb);

    let category = match class.as_str() {
        "DISPLAY" => ComponentCategory::Gpu,
        "NET" => {
            if !physical || VIRTUAL_MARKERS.iter().any(|m| lname.contains(m)) {
                return None;
            }
            if ["wi-fi", "wifi", "wireless", "wlan", "802.11", "wi\u{2011}fi"].iter().any(|m| lname.contains(m)) {
                ComponentCategory::Wifi
            } else {
                ComponentCategory::Ethernet
            }
        }
        "BLUETOOTH" => {
            if !physical || VIRTUAL_MARKERS.iter().any(|m| lname.contains(m)) {
                return None;
            }
            ComponentCategory::Bluetooth
        }
        "SYSTEM" => {
            if !physical || !CHIPSET_MARKERS.iter().any(|m| lname.contains(m)) {
                return None;
            }
            ComponentCategory::Chipset
        }
        "MEDIA" => {
            if !lname.contains("audio") || !(physical || hwid.to_ascii_uppercase().starts_with("HDAUDIO")) {
                return None;
            }
            ComponentCategory::Audio
        }
        "HDC" | "SCSIADAPTER" => {
            if !physical {
                return None;
            }
            ComponentCategory::Storage
        }
        "FIRMWARE" => return None,
        _ => return None,
    };

    let version = s(d, "DriverVersion");
    let provider = s(d, "DriverProviderName");
    Some(HardwareComponent {
        key: ids.key.clone().unwrap_or_else(|| format!("{}:{}", class.to_ascii_lowercase(), lname)),
        category,
        bus: ids.bus,
        vendor_name: normalized_vendor(&clean_opt(s(d, "Manufacturer").as_deref()), &ids.vendor_id),
        product_name: name,
        vendor_id: ids.vendor_id.clone(),
        device_id: ids.device_id,
        subsystem_vendor_id: ids.subsys_vendor,
        subsystem_device_id: ids.subsys_device,
        revision: ids.revision,
        class_code: None,
        driver: Some(DriverInfo {
            name: s(d, "InfName"),
            normalized_version: normalise_driver_version(ids.vendor_id.as_deref(), version.as_deref()),
            version,
            provider,
            date: date(d, "DriverDate"),
            in_tree: false,
        }),
    })
}

fn normalized_vendor(name: &Option<String>, vendor_id: &Option<String>) -> Option<String> {
    let known = match vendor_id.as_deref() {
        Some("10de") => Some("NVIDIA Corporation"),
        Some("1002") => Some("Advanced Micro Devices, Inc. [AMD/ATI]"),
        Some("1022") => Some("Advanced Micro Devices, Inc. [AMD]"),
        Some("8086") => Some("Intel Corporation"),
        Some("14c3") | Some("0e8d") => Some("MEDIATEK Corp."),
        Some("10ec") | Some("0bda") => Some("Realtek Semiconductor Corp."),
        Some("17cb") => Some("Qualcomm"),
        _ => None,
    };
    name.clone().filter(|n| !n.starts_with('(')).or_else(|| known.map(String::from))
}

/// Vendor-facing version where the OS reports an internal one.
pub fn normalise_driver_version(vendor_id: Option<&str>, version: Option<&str>) -> Option<String> {
    match (vendor_id, version) {
        (Some("10de"), Some(v)) => nvidia_windows_to_public(v),
        _ => None,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn hardware_id_parsing_drops_instance_suffix() {
        let p = parse_hardware_id(r"PCI\VEN_10DE&DEV_25AD&SUBSYS_16F21043&REV_A1\4&2B7A1C3&0&0008");
        assert_eq!(p.key.as_deref(), Some("pci:10de:25ad"));
        assert_eq!(p.vendor_id.as_deref(), Some("10de"));
        assert_eq!(p.device_id.as_deref(), Some("25ad"));
        assert_eq!(p.subsys_vendor.as_deref(), Some("1043"));
        assert_eq!(p.subsys_device.as_deref(), Some("16f2"));
        assert_eq!(p.revision.as_deref(), Some("a1"));
        let u = parse_hardware_id(r"USB\VID_13D3&PID_3563&REV_0100");
        assert_eq!(u.bus, Bus::Usb);
        assert_eq!(u.key.as_deref(), Some("usb:13d3:3563"));
        assert!(parse_hardware_id(r"SWD\MSRRAS\MS_NDISWANIP").key.is_none());
    }

    #[test]
    fn legacy_date_format() {
        let v: Value = serde_json::json!({"DriverDate": "/Date(1731456000000)/"});
        assert_eq!(date(&v, "DriverDate").as_deref(), Some("2024-11-13"));
        let v: Value = serde_json::json!({"DriverDate": "2024-11-13"});
        assert_eq!(date(&v, "DriverDate").as_deref(), Some("2024-11-13"));
    }
}
