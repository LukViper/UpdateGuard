//! Detects installed-version changes between two scans.

use std::collections::BTreeMap;

use serde::{Deserialize, Serialize};

use crate::model::SystemProfile;

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "snake_case")]
pub enum ChangeKind {
    Added,
    Removed,
    Updated,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct VersionChange {
    /// e.g. `driver`, `package`, `os_build`, `kernel`, `bios`.
    pub subject: String,
    pub name: String,
    pub kind: ChangeKind,
    pub from: Option<String>,
    pub to: Option<String>,
}

fn versions(p: &SystemProfile) -> BTreeMap<(String, String), String> {
    let mut m = BTreeMap::new();
    for c in &p.components {
        if let Some(d) = &c.driver {
            if let Some(v) = d.normalized_version.as_ref().or(d.version.as_ref()) {
                let name = c.product_name.clone().unwrap_or_else(|| c.key.clone());
                m.insert(("driver".to_string(), name), v.clone());
            }
        }
    }
    let mut pkgs: BTreeMap<String, Vec<String>> = BTreeMap::new();
    for pkg in &p.packages {
        pkgs.entry(pkg.name.clone()).or_default().push(pkg.version.clone());
    }
    for (name, mut vs) in pkgs {
        vs.sort();
        m.insert(("package".to_string(), name), vs.join(", "));
    }
    if let Some(b) = &p.os.build {
        m.insert(("os_build".into(), p.os.name.clone().unwrap_or_default()), b.clone());
    }
    if let Some(k) = &p.os.kernel_version {
        m.insert(("kernel".into(), "running kernel".into()), k.clone());
    }
    if let Some(b) = &p.firmware.bios_version {
        m.insert(("bios".into(), "BIOS".into()), b.clone());
    }
    m
}

pub fn diff_profiles(old: &SystemProfile, new: &SystemProfile) -> Vec<VersionChange> {
    let (a, b) = (versions(old), versions(new));
    let mut out = Vec::new();
    for (key, new_v) in &b {
        match a.get(key) {
            None => out.push(VersionChange { subject: key.0.clone(), name: key.1.clone(), kind: ChangeKind::Added, from: None, to: Some(new_v.clone()) }),
            Some(old_v) if old_v != new_v => out.push(VersionChange {
                subject: key.0.clone(),
                name: key.1.clone(),
                kind: ChangeKind::Updated,
                from: Some(old_v.clone()),
                to: Some(new_v.clone()),
            }),
            _ => {}
        }
    }
    for (key, old_v) in &a {
        if !b.contains_key(key) {
            out.push(VersionChange { subject: key.0.clone(), name: key.1.clone(), kind: ChangeKind::Removed, from: Some(old_v.clone()), to: None });
        }
    }
    out
}
