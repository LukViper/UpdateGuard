//! Linux detection: /etc/os-release, /proc, /sys, lspci, modinfo, dkms, rpm/dpkg, fwupd.
//!
//! Every path is resolved relative to `root` so tests can run against a fake tree.

use std::collections::{BTreeMap, HashMap, HashSet};
use std::fs;
use std::path::{Path, PathBuf};
use std::time::Duration;

use crate::cmd::{CommandError, CommandRunner};
use crate::ids::IdDatabase;
use crate::model::*;
use crate::util::{clean, clean_opt, hex_id};

const CMD_TIMEOUT: Duration = Duration::from_secs(10);
const FWUPD_TIMEOUT: Duration = Duration::from_secs(20);

/// Packages whose versions matter for driver/kernel/firmware advice.
const RPM_PACKAGES: &[&str] = &[
    "kernel",
    "kernel-core",
    "linux-firmware",
    "mt7xxx-firmware",
    "iwlwifi-mvm-firmware",
    "iwlwifi-dvm-firmware",
    "nvidia-gpu-firmware",
    "amd-gpu-firmware",
    "intel-gpu-firmware",
    "realtek-firmware",
    "atheros-firmware",
    "mesa-dri-drivers",
    "mesa-vulkan-drivers",
    "akmod-nvidia",
    "kmod-nvidia",
    "xorg-x11-drv-nvidia",
    "nvidia-driver",
    "microcode_ctl",
];
const DPKG_PATTERNS: &[&str] = &[
    "linux-image-*",
    "linux-firmware",
    "nvidia-driver-*",
    "libgl1-mesa-dri",
    "mesa-vulkan-drivers",
    "firmware-*",
    "intel-microcode",
    "amd64-microcode",
];

pub struct LinuxProbe<'a> {
    root: PathBuf,
    runner: &'a dyn CommandRunner,
}

impl<'a> LinuxProbe<'a> {
    pub fn new(root: impl Into<PathBuf>, runner: &'a dyn CommandRunner) -> Self {
        Self { root: root.into(), runner }
    }

    fn path(&self, p: &str) -> PathBuf {
        self.root.join(p.trim_start_matches('/'))
    }

    fn read(&self, p: &str) -> Option<String> {
        fs::read_to_string(self.path(p)).ok()
    }

    fn read_trim(&self, p: &str) -> Option<String> {
        self.read(p).and_then(|s| clean(&s))
    }

    fn run(&self, program: &str, args: &[&str], timeout: Duration, warnings: &mut Warnings) -> Option<String> {
        match self.runner.run(program, args, timeout) {
            Ok(out) => match out.ok_stdout() {
                Ok(stdout) => Some(stdout),
                Err(e) => {
                    warnings.push(program, e);
                    None
                }
            },
            Err(e) => {
                warnings.push(program, e.to_string());
                None
            }
        }
    }

    pub fn scan(&self) -> SystemProfile {
        let started = std::time::Instant::now();
        let mut w = Warnings::default();
        let os = self.os_info(&mut w);
        let machine = self.machine_info(&mut w);
        let cpu = self.cpu_info(&mut w);
        let kernel = os.kernel_version.clone();
        let modules = self.kernel_modules(&mut w);
        let mut components = self.pci_components(&mut w);
        components.extend(self.usb_components(&mut w));
        self.attach_drivers(&mut components, kernel.as_deref(), &mut w);
        let dkms = self.dkms(&mut w);
        let packages = self.packages(&os, &mut w);
        let firmware = self.firmware(&mut w);
        components.sort_by(|a, b| a.category.cmp(&b.category).then(a.key.cmp(&b.key)));
        SystemProfile {
            schema_version: PROFILE_SCHEMA_VERSION,
            scanned_at: chrono::Utc::now(),
            scan_duration_ms: started.elapsed().as_millis() as u64,
            platform: Platform::Linux,
            os,
            machine,
            firmware,
            cpu,
            components,
            kernel_modules: modules,
            dkms,
            packages,
            warnings: w.0,
        }
    }

    // ---------------------------------------------------------------- OS

    fn os_info(&self, w: &mut Warnings) -> OsInfo {
        let release = self
            .read("/etc/os-release")
            .or_else(|| self.read("/usr/lib/os-release"))
            .map(|c| parse_os_release(&c))
            .unwrap_or_else(|| {
                w.push("os-release", "neither /etc/os-release nor /usr/lib/os-release is readable");
                HashMap::new()
            });
        let kernel = self.read_trim("/proc/sys/kernel/osrelease");
        if kernel.is_none() {
            w.push("kernel", "/proc/sys/kernel/osrelease is not readable");
        }
        os_info_from_release(&release, kernel, std::env::consts::ARCH)
    }

    fn machine_info(&self, w: &mut Warnings) -> MachineInfo {
        let dmi = |f: &str| self.read_trim(&format!("/sys/class/dmi/id/{f}"));
        let info = MachineInfo {
            manufacturer: dmi("sys_vendor"),
            model: dmi("product_name"),
            family: dmi("product_family"),
            product_version: dmi("product_version"),
            board_vendor: dmi("board_vendor"),
            board_name: dmi("board_name"),
            sku: dmi("product_sku"),
        };
        if info.manufacturer.is_none() && info.model.is_none() {
            w.push("dmi", "DMI information unavailable (virtual machine, container or restricted /sys)");
        }
        info
    }

    fn cpu_info(&self, w: &mut Warnings) -> Option<CpuInfo> {
        match self.read("/proc/cpuinfo") {
            Some(c) => Some(parse_cpuinfo(&c)),
            None => {
                w.push("cpu", "/proc/cpuinfo is not readable");
                None
            }
        }
    }

    fn kernel_modules(&self, w: &mut Warnings) -> Vec<KernelModule> {
        let Some(content) = self.read("/proc/modules") else {
            w.push("modules", "/proc/modules is not readable");
            return Vec::new();
        };
        let mut names = parse_proc_modules(&content);
        names.sort();
        names
            .into_iter()
            .map(|name| {
                let version = self.read_trim(&format!("/sys/module/{name}/version"));
                KernelModule { name, version }
            })
            .collect()
    }

    // ---------------------------------------------------------------- PCI

    fn pci_components(&self, w: &mut Warnings) -> Vec<HardwareComponent> {
        let dir = self.path("/sys/bus/pci/devices");
        let Ok(entries) = fs::read_dir(&dir) else {
            w.push("pci", "/sys/bus/pci/devices is not readable");
            return Vec::new();
        };
        let lspci_names = self
            .run("lspci", &["-mm", "-nn", "-D"], CMD_TIMEOUT, w)
            .map(|o| parse_lspci_mm_nn(&o))
            .unwrap_or_default();
        let ids = if lspci_names.is_empty() { self.id_db("pci.ids") } else { None };
        let wireless_slots = self.wireless_parents();

        let mut out = Vec::new();
        for entry in entries.flatten() {
            let slot = entry.file_name().to_string_lossy().to_string();
            let p = entry.path();
            let read = |f: &str| fs::read_to_string(p.join(f)).ok();
            let class = read("class").and_then(|c| u32::from_str_radix(c.trim().trim_start_matches("0x"), 16).ok());
            let Some(class) = class else { continue };
            let mut category = match classify_pci(class) {
                Some(c) => c,
                None => continue,
            };
            if wireless_slots.contains(&slot) {
                category = ComponentCategory::Wifi;
            }
            let vendor_id = read("vendor").and_then(|v| hex_id(&v));
            let device_id = read("device").and_then(|v| hex_id(&v));
            let (vendor_name, product_name) = match lspci_names.get(&slot) {
                Some((v, d)) => (clean(v), clean(d)),
                None => match (&ids, &vendor_id, &device_id) {
                    (Some(db), Some(v), Some(d)) => (db.vendor(v).map(String::from), db.device(v, d).map(String::from)),
                    _ => (None, None),
                },
            };
            out.push(HardwareComponent {
                key: format!("pci:{slot}"),
                category,
                bus: Bus::Pci,
                vendor_name,
                product_name,
                vendor_id,
                device_id,
                subsystem_vendor_id: read("subsystem_vendor").and_then(|v| hex_id(&v)),
                subsystem_device_id: read("subsystem_device").and_then(|v| hex_id(&v)),
                revision: read("revision").map(|r| r.trim().trim_start_matches("0x").to_string()),
                class_code: Some(format!("{class:06x}")),
                driver: driver_link_name(&p).map(|name| DriverInfo { name: Some(name), ..Default::default() }),
            });
        }
        out
    }

    /// PCI slots / USB device dirs that back a wireless network interface.
    fn wireless_parents(&self) -> HashSet<String> {
        let mut set = HashSet::new();
        let Ok(entries) = fs::read_dir(self.path("/sys/class/net")) else { return set };
        for entry in entries.flatten() {
            let p = entry.path();
            if !(p.join("wireless").exists() || p.join("phy80211").exists()) {
                continue;
            }
            if let Ok(dev) = fs::canonicalize(p.join("device")) {
                if let Some(name) = dev.file_name() {
                    set.insert(name.to_string_lossy().to_string());
                }
                // USB interface (3-14:1.0) -> parent device (3-14)
                if let Some(parent) = dev.parent().and_then(|x| x.file_name()) {
                    set.insert(parent.to_string_lossy().to_string());
                }
            }
        }
        set
    }

    fn id_db(&self, file: &str) -> Option<IdDatabase> {
        ["/usr/share/hwdata/", "/usr/share/misc/", "/usr/share/"]
            .iter()
            .find_map(|d| self.read(&format!("{d}{file}")))
            .map(|c| IdDatabase::parse(&c))
    }

    // ---------------------------------------------------------------- USB

    fn usb_components(&self, w: &mut Warnings) -> Vec<HardwareComponent> {
        let mut bluetooth_parents: HashMap<String, Option<String>> = HashMap::new();
        if let Ok(entries) = fs::read_dir(self.path("/sys/class/bluetooth")) {
            for entry in entries.flatten() {
                let name = entry.file_name().to_string_lossy().to_string();
                if !name.starts_with("hci") || name.contains(':') {
                    continue;
                }
                if let Ok(iface) = fs::canonicalize(entry.path().join("device")) {
                    let driver = driver_link_name(&iface);
                    if let Some(parent) = iface.parent() {
                        if parent.join("idVendor").exists() {
                            bluetooth_parents.insert(parent.to_string_lossy().to_string(), driver);
                        }
                    }
                }
            }
        }
        let wireless = self.wireless_parents();
        let Ok(entries) = fs::read_dir(self.path("/sys/bus/usb/devices")) else {
            w.push("usb", "/sys/bus/usb/devices is not readable");
            return Vec::new();
        };
        let ids = self.id_db("usb.ids");
        let mut out = Vec::new();
        for entry in entries.flatten() {
            let name = entry.file_name().to_string_lossy().to_string();
            let Ok(p) = fs::canonicalize(entry.path()) else { continue };
            if !p.join("idVendor").exists() {
                continue;
            }
            let key = p.to_string_lossy().to_string();
            let (category, driver) = if let Some(d) = bluetooth_parents.get(&key) {
                (ComponentCategory::Bluetooth, d.clone())
            } else if wireless.contains(&name) {
                (ComponentCategory::Wifi, first_interface_driver(&p))
            } else if has_bluetooth_interface(&p) {
                (ComponentCategory::Bluetooth, first_interface_driver(&p))
            } else {
                continue;
            };
            let read = |f: &str| fs::read_to_string(p.join(f)).ok();
            let vendor_id = read("idVendor").and_then(|v| hex_id(&v));
            let device_id = read("idProduct").and_then(|v| hex_id(&v));
            let db_vendor = match (&ids, &vendor_id) {
                (Some(db), Some(v)) => db.vendor(v).map(String::from),
                _ => None,
            };
            let db_device = match (&ids, &vendor_id, &device_id) {
                (Some(db), Some(v), Some(d)) => db.device(v, d).map(String::from),
                _ => None,
            };
            out.push(HardwareComponent {
                key: format!("usb:{name}"),
                category,
                bus: Bus::Usb,
                vendor_name: db_vendor.or_else(|| clean_opt(read("manufacturer").as_deref())),
                product_name: db_device.or_else(|| clean_opt(read("product").as_deref())),
                vendor_id,
                device_id,
                subsystem_vendor_id: None,
                subsystem_device_id: None,
                revision: read("bcdDevice").map(|s| s.trim().to_string()),
                class_code: None,
                driver: driver.map(|name| DriverInfo { name: Some(name), ..Default::default() }),
            });
        }
        out
    }

    // ---------------------------------------------------------------- drivers

    fn attach_drivers(&self, components: &mut [HardwareComponent], kernel: Option<&str>, w: &mut Warnings) {
        let nvidia_proc = self.read("/proc/driver/nvidia/version");
        for c in components.iter_mut() {
            let Some(driver) = c.driver.as_mut() else { continue };
            let Some(name) = driver.name.clone() else { continue };
            let module = name.replace('-', "_");
            let taint = self.read(&format!("/sys/module/{module}/taint")).unwrap_or_default();
            let out_of_tree = taint.contains('O');
            let module_version = self
                .read_trim(&format!("/sys/module/{module}/version"))
                .or_else(|| if out_of_tree { self.modinfo_version(&module, w) } else { None });
            if out_of_tree || module.starts_with("nvidia") {
                driver.in_tree = false;
                driver.version = module_version;
            } else {
                driver.in_tree = true;
                driver.version = kernel.map(String::from);
            }
            driver.provider = Some(if module.starts_with("nvidia") {
                match &nvidia_proc {
                    Some(v) if v.contains("Open Kernel Module") => "NVIDIA (open kernel module)".to_string(),
                    Some(_) => "NVIDIA (proprietary kernel module)".to_string(),
                    None => "NVIDIA".to_string(),
                }
            } else if driver.in_tree {
                "Linux kernel (in-tree)".to_string()
            } else {
                "Out-of-tree module".to_string()
            });
        }
    }

    fn modinfo_version(&self, module: &str, w: &mut Warnings) -> Option<String> {
        self.run("modinfo", &["-F", "version", module], CMD_TIMEOUT, w)
            .and_then(|s| s.lines().next().and_then(clean))
    }

    fn dkms(&self, w: &mut Warnings) -> Vec<DkmsEntry> {
        match self.runner.run("dkms", &["status"], CMD_TIMEOUT) {
            Ok(out) => parse_dkms_status(&out.stdout),
            Err(CommandError::NotFound(_)) => Vec::new(), // DKMS simply not in use.
            Err(e) => {
                w.push("dkms", e.to_string());
                Vec::new()
            }
        }
    }

    fn packages(&self, os: &OsInfo, w: &mut Warnings) -> Vec<PackageInfo> {
        let is_rpm = os.distro_id.iter().chain(os.distro_like.iter()).any(|d| {
            matches!(d.as_str(), "fedora" | "rhel" | "centos" | "suse" | "opensuse" | "rocky" | "almalinux")
        });
        if is_rpm {
            let mut args = vec!["-q", "--qf", "%{NAME}\\t%{VERSION}-%{RELEASE}\\t%{ARCH}\\n"];
            args.extend_from_slice(RPM_PACKAGES);
            // rpm exits non-zero when any listed package is missing; stdout is still valid.
            return match self.runner.run("rpm", &args, CMD_TIMEOUT) {
                Ok(out) => parse_rpm_query(&out.stdout),
                Err(e) => {
                    w.push("packages", e.to_string());
                    Vec::new()
                }
            };
        }
        let mut args = vec!["-W", "-f=${Package}\\t${Version}\\t${Architecture}\\t${db:Status-Abbrev}\\n"];
        args.extend_from_slice(DPKG_PATTERNS);
        match self.runner.run("dpkg-query", &args, CMD_TIMEOUT) {
            Ok(out) => parse_dpkg_query(&out.stdout),
            Err(CommandError::NotFound(_)) => {
                w.push("packages", "no supported package manager query tool found (rpm or dpkg-query)");
                Vec::new()
            }
            Err(e) => {
                w.push("packages", e.to_string());
                Vec::new()
            }
        }
    }

    fn firmware(&self, w: &mut Warnings) -> FirmwareInfo {
        let dmi = |f: &str| self.read_trim(&format!("/sys/class/dmi/id/{f}"));
        let mut info = FirmwareInfo {
            bios_vendor: dmi("bios_vendor"),
            bios_version: dmi("bios_version"),
            bios_date: dmi("bios_date"),
            ..Default::default()
        };
        match self.runner.run("fwupdmgr", &["get-devices", "--json"], FWUPD_TIMEOUT) {
            Ok(out) if out.success() => info.devices = parse_fwupd_devices(&out.stdout),
            Ok(out) => w.push("fwupd", format!("get-devices failed: {}", out.stderr.lines().last().unwrap_or("").trim())),
            Err(CommandError::NotFound(_)) => {
                w.push("fwupd", "fwupdmgr not installed; device firmware versions and LVFS updates unavailable")
            }
            Err(e) => w.push("fwupd", e.to_string()),
        }
        // Uses fwupd's locally cached LVFS metadata; exit code 2 means "nothing to do".
        match self.runner.run("fwupdmgr", &["get-updates", "--json"], FWUPD_TIMEOUT) {
            Ok(out) if out.success() => info.available_updates = parse_fwupd_updates(&out.stdout),
            Ok(out) if out.code == Some(2) => {}
            Ok(out) => w.push("fwupd", format!("get-updates failed: {}", out.stderr.lines().last().unwrap_or("").trim())),
            Err(CommandError::NotFound(_)) => {}
            Err(e) => w.push("fwupd", e.to_string()),
        }
        info
    }
}

fn driver_link_name(dev: &Path) -> Option<String> {
    fs::read_link(dev.join("driver")).ok().and_then(|t| t.file_name().map(|n| n.to_string_lossy().to_string()))
}

fn usb_interfaces(dev: &Path) -> Vec<PathBuf> {
    let Some(name) = dev.file_name().map(|n| n.to_string_lossy().to_string()) else { return Vec::new() };
    fs::read_dir(dev)
        .map(|rd| {
            rd.flatten()
                .map(|e| e.path())
                .filter(|p| p.file_name().map(|n| n.to_string_lossy().starts_with(&format!("{name}:"))).unwrap_or(false))
                .collect()
        })
        .unwrap_or_default()
}

fn has_bluetooth_interface(dev: &Path) -> bool {
    usb_interfaces(dev).iter().any(|i| {
        let r = |f: &str| fs::read_to_string(i.join(f)).map(|s| s.trim().to_ascii_lowercase()).unwrap_or_default();
        r("bInterfaceClass") == "e0" && r("bInterfaceSubClass") == "01" && r("bInterfaceProtocol") == "01"
    })
}

fn first_interface_driver(dev: &Path) -> Option<String> {
    usb_interfaces(dev).iter().find_map(|i| driver_link_name(i))
}

// ==================================================================== parsers

pub fn parse_os_release(content: &str) -> HashMap<String, String> {
    content
        .lines()
        .filter_map(|l| {
            let l = l.trim();
            if l.starts_with('#') {
                return None;
            }
            let (k, v) = l.split_once('=')?;
            Some((k.trim().to_string(), v.trim().trim_matches('"').trim_matches('\'').to_string()))
        })
        .collect()
}

pub fn os_info_from_release(release: &HashMap<String, String>, kernel: Option<String>, arch: &str) -> OsInfo {
    let get = |k: &str| release.get(k).and_then(|v| clean(v));
    OsInfo {
        family: "linux".into(),
        name: get("PRETTY_NAME").or_else(|| get("NAME")),
        distro_id: get("ID").map(|s| s.to_ascii_lowercase()),
        distro_like: get("ID_LIKE").map(|s| s.split_whitespace().map(|x| x.to_ascii_lowercase()).collect()).unwrap_or_default(),
        version: get("VERSION_ID"),
        version_codename: get("VERSION_CODENAME").or_else(|| get("UBUNTU_CODENAME")),
        display_version: get("VERSION"),
        build: None,
        edition: get("VARIANT"),
        kernel_version: kernel,
        architecture: arch.to_string(),
    }
}

pub fn parse_cpuinfo(content: &str) -> CpuInfo {
    let mut info = CpuInfo::default();
    let mut processors = 0u32;
    for line in content.lines() {
        let Some((k, v)) = line.split_once(':') else { continue };
        let (k, v) = (k.trim(), v.trim());
        match k {
            "processor" => processors += 1,
            "model name" if info.model.is_none() => info.model = clean(v),
            "vendor_id" if info.vendor.is_none() => info.vendor = clean(v),
            "microcode" if info.microcode.is_none() => info.microcode = clean(v),
            "cpu cores" if info.cores.is_none() => info.cores = v.parse().ok(),
            "siblings" if info.threads.is_none() => info.threads = v.parse().ok(),
            // ARM
            "CPU implementer" if info.vendor.is_none() => info.vendor = clean(v),
            _ => {}
        }
    }
    if info.threads.is_none() && processors > 0 {
        info.threads = Some(processors);
    }
    info
}

/// Parses `lspci -mm -nn -D` into slot -> (vendor name, device name).
pub fn parse_lspci_mm_nn(content: &str) -> HashMap<String, (String, String)> {
    let mut map = HashMap::new();
    for line in content.lines() {
        let Some((slot, rest)) = line.split_once(' ') else { continue };
        let quoted: Vec<String> = rest.split('"').skip(1).step_by(2).map(String::from).collect();
        if quoted.len() < 3 {
            continue;
        }
        map.insert(slot.to_string(), (strip_trailing_id(&quoted[1]), strip_trailing_id(&quoted[2])));
    }
    map
}

fn strip_trailing_id(s: &str) -> String {
    let s = s.trim();
    if let Some(idx) = s.rfind(" [") {
        let tail = &s[idx + 2..];
        if tail.len() == 5 && tail.ends_with(']') && tail[..4].chars().all(|c| c.is_ascii_hexdigit()) {
            return s[..idx].to_string();
        }
    }
    s.to_string()
}

pub fn classify_pci(class: u32) -> Option<ComponentCategory> {
    let base = class >> 16;
    let sub = (class >> 8) & 0xff;
    match (base, sub) {
        (0x03, _) => Some(ComponentCategory::Gpu),
        (0x02, 0x80) => Some(ComponentCategory::Wifi),
        (0x02, 0x00) => Some(ComponentCategory::Ethernet),
        (0x04, 0x03) | (0x04, 0x01) => Some(ComponentCategory::Audio),
        (0x06, 0x00) | (0x06, 0x01) | (0x0c, 0x05) | (0x07, 0x80) => Some(ComponentCategory::Chipset),
        (0x01, 0x08) | (0x01, 0x06) => Some(ComponentCategory::Storage),
        (0x0d, 0x11) => Some(ComponentCategory::Bluetooth),
        _ => None,
    }
}

pub fn parse_proc_modules(content: &str) -> Vec<String> {
    content.lines().filter_map(|l| l.split_whitespace().next().map(String::from)).collect()
}

/// Supports both `dkms status` formats:
/// `nvidia/580.95.05, 6.8.0-48-generic, x86_64: installed` and
/// `nvidia, 470.256.02, 5.15.0-91-generic, x86_64: installed`.
pub fn parse_dkms_status(content: &str) -> Vec<DkmsEntry> {
    let mut out = Vec::new();
    for line in content.lines() {
        let Some((left, status)) = line.rsplit_once(':') else { continue };
        let parts: Vec<&str> = left.split(',').map(str::trim).filter(|s| !s.is_empty()).collect();
        if parts.is_empty() {
            continue;
        }
        let (module, version, rest) = match parts[0].split_once('/') {
            Some((m, v)) => (m.to_string(), v.to_string(), &parts[1..]),
            None if parts.len() >= 2 => (parts[0].to_string(), parts[1].to_string(), &parts[2..]),
            None => continue,
        };
        // Status may carry trailing warnings: "installed (WARNING! Diff between built and installed module!)"
        let status = status.split_whitespace().next().unwrap_or("").to_string();
        out.push(DkmsEntry {
            module,
            version,
            kernel: rest.first().map(|s| s.to_string()),
            arch: rest.get(1).map(|s| s.to_string()),
            status,
        });
    }
    out
}

pub fn parse_rpm_query(content: &str) -> Vec<PackageInfo> {
    content
        .lines()
        .filter_map(|l| {
            let mut it = l.split('\t');
            let (name, version) = (it.next()?.trim(), it.next()?.trim());
            if name.is_empty() || version.is_empty() || name.starts_with("package ") {
                return None;
            }
            Some(PackageInfo {
                name: name.to_string(),
                version: version.to_string(),
                arch: it.next().map(|a| a.trim().to_string()),
                manager: "rpm".into(),
            })
        })
        .collect()
}

pub fn parse_dpkg_query(content: &str) -> Vec<PackageInfo> {
    content
        .lines()
        .filter_map(|l| {
            let f: Vec<&str> = l.split('\t').collect();
            if f.len() < 4 || !f[3].trim().starts_with("ii") || f[1].trim().is_empty() {
                return None;
            }
            Some(PackageInfo {
                name: f[0].trim().to_string(),
                version: f[1].trim().to_string(),
                arch: Some(f[2].trim().to_string()),
                manager: "dpkg".into(),
            })
        })
        .collect()
}

pub fn parse_fwupd_devices(json: &str) -> Vec<FirmwareDevice> {
    let Ok(v) = serde_json::from_str::<serde_json::Value>(json) else { return Vec::new() };
    let mut seen = BTreeMap::new();
    for d in v.get("Devices").and_then(|d| d.as_array()).into_iter().flatten() {
        let (Some(name), Some(version)) = (d.get("Name").and_then(|x| x.as_str()), d.get("Version").and_then(|x| x.as_str())) else {
            continue;
        };
        let plugin = d.get("Plugin").and_then(|x| x.as_str()).map(String::from);
        seen.entry((name.to_string(), plugin.clone())).or_insert(FirmwareDevice {
            name: name.to_string(),
            vendor: d.get("Vendor").and_then(|x| x.as_str()).and_then(clean),
            version: Some(version.to_string()),
            plugin,
        });
    }
    seen.into_values().collect()
}

pub fn parse_fwupd_updates(json: &str) -> Vec<FirmwareUpdateHint> {
    let Ok(v) = serde_json::from_str::<serde_json::Value>(json) else { return Vec::new() };
    let mut out = Vec::new();
    for d in v.get("Devices").and_then(|d| d.as_array()).into_iter().flatten() {
        let Some(name) = d.get("Name").and_then(|x| x.as_str()) else { continue };
        let current = d.get("Version").and_then(|x| x.as_str()).map(String::from);
        // Releases are ordered newest first; report the newest one.
        let Some(r) = d.get("Releases").and_then(|r| r.as_array()).and_then(|r| r.first()) else { continue };
        let Some(version) = r.get("Version").and_then(|x| x.as_str()) else { continue };
        let created = r.get("Created").and_then(|x| x.as_i64()).and_then(|ts| chrono::DateTime::from_timestamp(ts, 0)).map(|d| d.to_rfc3339());
        out.push(FirmwareUpdateHint {
            device_name: name.to_string(),
            vendor: r.get("Vendor").or_else(|| d.get("Vendor")).and_then(|x| x.as_str()).and_then(clean),
            current_version: current,
            available_version: version.to_string(),
            summary: r.get("Summary").and_then(|x| x.as_str()).map(String::from),
            release_date: created,
            details_url: r.get("Homepage").or_else(|| r.get("DetailsUrl")).and_then(|x| x.as_str()).map(String::from),
            source: "lvfs (via local fwupd)".into(),
        });
    }
    out
}
