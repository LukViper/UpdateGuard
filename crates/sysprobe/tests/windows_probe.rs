use sysprobe::cmd::{CommandError, MockRunner};
use sysprobe::model::{ComponentCategory, Warnings};
use sysprobe::windows::{parse_windows_cim_json, powershell_command_line, WindowsProbe};
use sysprobe::{to_matching_profile, Platform};

const FIXTURE: &str = include_str!("fixtures/windows_cim.json");

fn ps_key(shell: &str) -> String {
    powershell_command_line(shell)
}

#[test]
fn strips_utf8_bom_before_parse() {
    let mut bom = String::from('\u{feff}');
    bom.push_str(FIXTURE);
    let mut w = Warnings::default();
    let p = parse_windows_cim_json(&bom, &mut w);
    assert_eq!(p.os.display_version.as_deref(), Some("24H2"));
    assert!(w.0.is_empty(), "{:?}", w.0);
}

#[test]
fn encoded_command_is_stable_and_nonempty() {
    let a = sysprobe::windows::encoded_powershell_command();
    let b = sysprobe::windows::encoded_powershell_command();
    assert_eq!(a, b);
    assert!(a.len() > 100);
    assert!(powershell_command_line("powershell.exe").contains(&a));
}

#[test]
fn parses_os_build_and_edition() {
    let mut w = Warnings::default();
    let p = parse_windows_cim_json(FIXTURE, &mut w);
    assert_eq!(p.platform, Platform::Windows);
    assert_eq!(p.os.name.as_deref(), Some("Microsoft Windows 11 Home"));
    assert_eq!(p.os.display_version.as_deref(), Some("24H2"));
    assert_eq!(p.os.build.as_deref(), Some("10.0.26100.2314"));
    assert_eq!(p.os.edition.as_deref(), Some("Core"));
    assert_eq!(p.os.architecture, "x86_64");
    assert!(w.0.is_empty(), "{:?}", w.0);
}

#[test]
fn parses_machine_bios_cpu() {
    let p = parse_windows_cim_json(FIXTURE, &mut Warnings::default());
    assert_eq!(p.machine.manufacturer.as_deref(), Some("ASUSTeK COMPUTER INC."));
    assert_eq!(p.machine.family.as_deref(), Some("ASUS TUF Gaming F15"));
    assert_eq!(p.machine.sku, None, "OEM placeholder must be dropped");
    assert_eq!(p.firmware.bios_version.as_deref(), Some("FX506HF.312"));
    assert_eq!(p.firmware.bios_date.as_deref(), Some("2024-03-15"));
    let cpu = p.cpu.unwrap();
    assert_eq!(cpu.cores, Some(6));
    assert_eq!(cpu.threads, Some(12));
}

#[test]
fn classifies_components_and_skips_virtual_devices() {
    let p = parse_windows_cim_json(FIXTURE, &mut Warnings::default());
    let cats: Vec<_> = p.components.iter().map(|c| (c.category, c.key.as_str())).collect();
    assert!(cats.contains(&(ComponentCategory::Gpu, "pci:10de:25ad")));
    assert!(cats.contains(&(ComponentCategory::Gpu, "pci:8086:9a68")));
    assert!(cats.contains(&(ComponentCategory::Wifi, "pci:14c3:7961")));
    assert!(cats.contains(&(ComponentCategory::Ethernet, "pci:10ec:8168")));
    assert!(cats.contains(&(ComponentCategory::Bluetooth, "usb:13d3:3563")));
    assert!(cats.contains(&(ComponentCategory::Chipset, "pci:8086:43e0")));
    assert!(!p.components.iter().any(|c| c.product_name.as_deref().unwrap_or("").contains("WAN Miniport")));
    assert!(!p.components.iter().any(|c| c.product_name.as_deref().unwrap_or("").contains("Enumerator")));
    assert!(!p.components.iter().any(|c| c.product_name.as_deref().unwrap_or("").contains("host CPU bridge")));
}

#[test]
fn driver_versions_and_nvidia_normalisation() {
    let p = parse_windows_cim_json(FIXTURE, &mut Warnings::default());
    let gpu = p.components.iter().find(|c| c.device_id.as_deref() == Some("25ad")).unwrap();
    let d = gpu.driver.as_ref().unwrap();
    assert_eq!(d.version.as_deref(), Some("32.0.15.6636"));
    assert_eq!(d.normalized_version.as_deref(), Some("566.36"));
    assert_eq!(d.provider.as_deref(), Some("NVIDIA"));
    assert_eq!(d.date.as_deref(), Some("2024-12-05"));
    assert_eq!(d.name.as_deref(), Some("oem42.inf"));
    let wifi = p.components.iter().find(|c| c.category == ComponentCategory::Wifi).unwrap();
    assert_eq!(wifi.driver.as_ref().unwrap().version.as_deref(), Some("3.3.0.908"));
    assert_eq!(wifi.driver.as_ref().unwrap().normalized_version, None);
}

#[test]
fn probe_uses_powershell_and_falls_back_to_pwsh() {
    let runner = MockRunner::new().with(&ps_key("pwsh.exe"), FIXTURE);
    let p = WindowsProbe::new(&runner).scan();
    assert_eq!(p.os.display_version.as_deref(), Some("24H2"));
    assert!(p.warnings.is_empty(), "{:?}", p.warnings);
}

#[test]
fn missing_powershell_yields_warning_not_panic() {
    let p = WindowsProbe::new(&MockRunner::new()).scan();
    assert_eq!(p.os.family, "windows");
    assert!(p.components.is_empty());
    assert!(p.warnings.iter().any(|w| w.probe == "powershell"));
}

#[test]
fn powershell_timeout_and_garbage_output_are_reported() {
    let runner = MockRunner::new()
        .with_error(&ps_key("powershell.exe"), CommandError::Timeout("powershell.exe".into(), std::time::Duration::from_secs(90)))
        .with(&ps_key("pwsh.exe"), "not json");
    let p = WindowsProbe::new(&runner).scan();
    assert!(p.warnings.iter().any(|w| w.message.contains("timed out")));
    assert!(p.warnings.iter().any(|w| w.message.contains("could not parse")));
}

#[test]
fn partial_cim_output_is_tolerated() {
    let mut w = Warnings::default();
    let p = parse_windows_cim_json(r#"{"os":{"Caption":"Microsoft Windows 10 Pro","Version":"10.0.19045"},"drivers":null}"#, &mut w);
    assert_eq!(p.os.name.as_deref(), Some("Microsoft Windows 10 Pro"));
    assert_eq!(p.os.build.as_deref(), Some("10.0.19045"));
    assert!(p.cpu.is_none());
    assert!(w.0.iter().any(|x| x.probe == "drivers"));
}

#[test]
fn matching_profile_excludes_audio_and_storage() {
    let p = parse_windows_cim_json(FIXTURE, &mut Warnings::default());
    let m = to_matching_profile(&p);
    assert!(m.components.iter().all(|c| !matches!(c.category, ComponentCategory::Audio | ComponentCategory::Storage)));
    assert_eq!(m.os.build.as_deref(), Some("10.0.26100.2314"));
    let gpu = m.components.iter().find(|c| c.device_id.as_deref() == Some("25ad")).unwrap();
    assert_eq!(gpu.driver_normalized_version.as_deref(), Some("566.36"));
}
