//! The minimal subset of a `SystemProfile` that is sent to the backend for matching.
//!
//! Deliberately excludes: kernel module lists, BIOS dates, board names, SKU, scan
//! warnings and anything that is not needed to match updates and reports.

use serde::{Deserialize, Serialize};

use crate::model::*;

/// Packages that drive update discovery on Linux.
const RELEVANT_PACKAGE_PREFIXES: &[&str] = &[
    "kernel",
    "linux-image",
    "linux-firmware",
    "mt7xxx-firmware",
    "iwlwifi",
    "nvidia",
    "akmod-nvidia",
    "kmod-nvidia",
    "xorg-x11-drv-nvidia",
    "amd-gpu-firmware",
    "intel-gpu-firmware",
    "mesa-dri-drivers",
    "libgl1-mesa-dri",
];

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct MatchingOs {
    pub family: String,
    pub name: Option<String>,
    pub distro_id: Option<String>,
    pub distro_like: Vec<String>,
    pub version: Option<String>,
    pub version_codename: Option<String>,
    pub display_version: Option<String>,
    pub build: Option<String>,
    pub edition: Option<String>,
    pub kernel_version: Option<String>,
    pub architecture: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct MatchingComponent {
    pub category: ComponentCategory,
    pub bus: Bus,
    pub vendor_name: Option<String>,
    pub product_name: Option<String>,
    pub vendor_id: Option<String>,
    pub device_id: Option<String>,
    pub subsystem_vendor_id: Option<String>,
    pub subsystem_device_id: Option<String>,
    pub driver_name: Option<String>,
    pub driver_version: Option<String>,
    pub driver_normalized_version: Option<String>,
    pub driver_provider: Option<String>,
    pub driver_date: Option<String>,
    pub driver_in_tree: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct MatchingPackage {
    pub name: String,
    pub version: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct MatchingProfile {
    pub schema_version: u32,
    pub scanned_at: chrono::DateTime<chrono::Utc>,
    pub os: MatchingOs,
    pub machine_manufacturer: Option<String>,
    pub machine_model: Option<String>,
    pub machine_family: Option<String>,
    pub bios_version: Option<String>,
    pub cpu_vendor: Option<String>,
    pub cpu_model: Option<String>,
    pub components: Vec<MatchingComponent>,
    pub packages: Vec<MatchingPackage>,
    pub dkms: Vec<MatchingPackage>,
    pub firmware_updates: Vec<FirmwareUpdateHint>,
}

const MATCHED_CATEGORIES: &[ComponentCategory] = &[
    ComponentCategory::Gpu,
    ComponentCategory::Wifi,
    ComponentCategory::Bluetooth,
    ComponentCategory::Ethernet,
    ComponentCategory::Chipset,
];

pub fn to_matching_profile(p: &SystemProfile) -> MatchingProfile {
    MatchingProfile {
        schema_version: p.schema_version,
        scanned_at: p.scanned_at,
        os: MatchingOs {
            family: p.os.family.clone(),
            name: p.os.name.clone(),
            distro_id: p.os.distro_id.clone(),
            distro_like: p.os.distro_like.clone(),
            version: p.os.version.clone(),
            version_codename: p.os.version_codename.clone(),
            display_version: p.os.display_version.clone(),
            build: p.os.build.clone(),
            edition: p.os.edition.clone(),
            kernel_version: p.os.kernel_version.clone(),
            architecture: p.os.architecture.clone(),
        },
        machine_manufacturer: p.machine.manufacturer.clone(),
        machine_model: p.machine.model.clone(),
        machine_family: p.machine.family.clone(),
        bios_version: p.firmware.bios_version.clone(),
        cpu_vendor: p.cpu.as_ref().and_then(|c| c.vendor.clone()),
        cpu_model: p.cpu.as_ref().and_then(|c| c.model.clone()),
        components: p
            .components
            .iter()
            .filter(|c| MATCHED_CATEGORIES.contains(&c.category))
            .map(|c| {
                let d = c.driver.clone().unwrap_or_default();
                MatchingComponent {
                    category: c.category,
                    bus: c.bus,
                    vendor_name: c.vendor_name.clone(),
                    product_name: c.product_name.clone(),
                    vendor_id: c.vendor_id.clone(),
                    device_id: c.device_id.clone(),
                    subsystem_vendor_id: c.subsystem_vendor_id.clone(),
                    subsystem_device_id: c.subsystem_device_id.clone(),
                    driver_name: d.name,
                    driver_version: d.version,
                    driver_normalized_version: d.normalized_version,
                    driver_provider: d.provider,
                    driver_date: d.date,
                    driver_in_tree: d.in_tree,
                }
            })
            .collect(),
        packages: p
            .packages
            .iter()
            .filter(|pkg| RELEVANT_PACKAGE_PREFIXES.iter().any(|pre| pkg.name.starts_with(pre)))
            .map(|pkg| MatchingPackage { name: pkg.name.clone(), version: pkg.version.clone() })
            .collect(),
        dkms: p.dkms.iter().map(|d| MatchingPackage { name: d.module.clone(), version: d.version.clone() }).collect(),
        firmware_updates: p.firmware.available_updates.clone(),
    }
}
