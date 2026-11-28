use sysprobe::*;

pub fn profile(kernel: &str) -> SystemProfile {
    SystemProfile {
        schema_version: PROFILE_SCHEMA_VERSION,
        scanned_at: chrono::Utc::now(),
        scan_duration_ms: 1,
        platform: Platform::Linux,
        os: OsInfo {
            family: "linux".into(),
            distro_id: Some("fedora".into()),
            version: Some("44".into()),
            kernel_version: Some(kernel.into()),
            architecture: "x86_64".into(),
            ..Default::default()
        },
        machine: MachineInfo { manufacturer: Some("ASUSTeK COMPUTER INC.".into()), model: Some("ASUS TUF Gaming F15 FX506HF_FX506HF".into()), ..Default::default() },
        firmware: FirmwareInfo::default(),
        cpu: None,
        components: Vec::new(),
        kernel_modules: Vec::new(),
        dkms: Vec::new(),
        packages: Vec::new(),
        warnings: Vec::new(),
    }
}
