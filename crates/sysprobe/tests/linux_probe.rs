#![cfg(target_os = "linux")]

use std::fs;
use std::os::unix::fs::symlink;
use std::path::Path;

use sysprobe::cmd::MockRunner;
use sysprobe::linux::*;
use sysprobe::model::{Bus, ComponentCategory};
use sysprobe::{diff_profiles, to_matching_profile, ChangeKind};

const OS_RELEASE: &str = include_str!("fixtures/os-release-fedora44");
const LSPCI: &str = include_str!("fixtures/lspci_mm_nn.txt");
const CPUINFO: &str = include_str!("fixtures/cpuinfo.txt");
const FWUPD_UPDATES: &str = include_str!("fixtures/fwupd_get_updates.json");

fn write(root: &Path, rel: &str, content: &str) {
    let p = root.join(rel);
    fs::create_dir_all(p.parent().unwrap()).unwrap();
    fs::write(p, content).unwrap();
}

fn pci_device(root: &Path, slot: &str, class: &str, vendor: &str, device: &str, driver: Option<&str>) {
    let dev = format!("sys/devices/pci0000:00/{slot}");
    write(root, &format!("{dev}/class"), class);
    write(root, &format!("{dev}/vendor"), vendor);
    write(root, &format!("{dev}/device"), device);
    write(root, &format!("{dev}/subsystem_vendor"), "0x1043");
    write(root, &format!("{dev}/subsystem_device"), "0x16f2");
    write(root, &format!("{dev}/revision"), "0xa1");
    if let Some(d) = driver {
        fs::create_dir_all(root.join(format!("sys/bus/pci/drivers/{d}"))).unwrap();
        symlink(root.join(format!("sys/bus/pci/drivers/{d}")), root.join(format!("{dev}/driver"))).unwrap();
    }
    fs::create_dir_all(root.join("sys/bus/pci/devices")).unwrap();
    symlink(root.join(&dev), root.join(format!("sys/bus/pci/devices/{slot}"))).unwrap();
}

/// Builds a fake root resembling an ASUS TUF F15 running Fedora 44.
fn fake_fedora_root() -> tempfile::TempDir {
    let t = tempfile::tempdir().unwrap();
    let r = t.path();
    write(r, "etc/os-release", OS_RELEASE);
    write(r, "proc/sys/kernel/osrelease", "7.3.3-200.fc44.x86_64\n");
    write(r, "proc/cpuinfo", CPUINFO);
    write(r, "proc/modules", "nvidia 1 0 - Live 0x0 (OE)\nmt7921e 1 0 - Live 0x0\nbtusb 1 0 - Live 0x0\n");
    write(r, "proc/driver/nvidia/version", "NVRM version: NVIDIA UNIX Open Kernel Module for x86_64  620.70.06  Release Build\n");
    for (f, v) in [
        ("sys_vendor", "ASUSTeK COMPUTER INC.\n"),
        ("product_name", "ASUS TUF Gaming F15 FX506HF_FX506HF\n"),
        ("product_family", "ASUS TUF Gaming F15\n"),
        ("board_name", "FX506HF\n"),
        ("product_sku", "To Be Filled By O.E.M.\n"),
        ("bios_vendor", "American Megatrends International, LLC.\n"),
        ("bios_version", "FX506HF.312\n"),
        ("bios_date", "03/15/2024\n"),
    ] {
        write(r, &format!("sys/class/dmi/id/{f}"), v);
    }
    write(r, "sys/module/nvidia/version", "620.70.06\n");
    write(r, "sys/module/nvidia/taint", "OE\n");
    write(r, "sys/module/mt7921e/taint", "\n");
    write(r, "sys/module/btusb/version", "0.8\n");
    write(r, "sys/module/btusb/taint", "\n");

    pci_device(r, "0000:01:00.0", "0x030000", "0x10de", "0x25ad", Some("nvidia"));
    pci_device(r, "0000:2d:00.0", "0x028000", "0x14c3", "0x7961", Some("mt7921e"));
    pci_device(r, "0000:00:14.0", "0x0c0330", "0x8086", "0x43ed", Some("xhci_hcd")); // USB controller: ignored

    // Wireless interface backed by the MT7921.
    write(r, "sys/class/net/wlp45s0/wireless/.keep", "");
    symlink(r.join("sys/devices/pci0000:00/0000:2d:00.0"), r.join("sys/class/net/wlp45s0/device")).unwrap();

    // USB Bluetooth device 13d3:3563 with interface 3-14:1.0 bound to btusb.
    let usb = "sys/devices/pci0000:00/0000:00:14.0/usb3/3-14";
    write(r, &format!("{usb}/idVendor"), "13d3\n");
    write(r, &format!("{usb}/idProduct"), "3563\n");
    write(r, &format!("{usb}/product"), "Wireless_Device\n");
    write(r, &format!("{usb}/manufacturer"), "MediaTek Inc.\n");
    write(r, &format!("{usb}/3-14:1.0/bInterfaceClass"), "e0\n");
    write(r, &format!("{usb}/3-14:1.0/bInterfaceSubClass"), "01\n");
    write(r, &format!("{usb}/3-14:1.0/bInterfaceProtocol"), "01\n");
    fs::create_dir_all(r.join("sys/bus/usb/drivers/btusb")).unwrap();
    symlink(r.join("sys/bus/usb/drivers/btusb"), r.join(format!("{usb}/3-14:1.0/driver"))).unwrap();
    fs::create_dir_all(r.join("sys/bus/usb/devices")).unwrap();
    symlink(r.join(usb), r.join("sys/bus/usb/devices/3-14")).unwrap();
    fs::create_dir_all(r.join("sys/class/bluetooth/hci0")).unwrap();
    symlink(r.join(format!("{usb}/3-14:1.0")), r.join("sys/class/bluetooth/hci0/device")).unwrap();
    // A USB keyboard must not be reported.
    write(r, "sys/devices/pci0000:00/0000:00:14.0/usb3/3-3/idVendor", "258a\n");
    write(r, "sys/devices/pci0000:00/0000:00:14.0/usb3/3-3/idProduct", "002a\n");
    symlink(r.join("sys/devices/pci0000:00/0000:00:14.0/usb3/3-3"), r.join("sys/bus/usb/devices/3-3")).unwrap();
    t
}

fn fedora_runner() -> MockRunner {
    MockRunner::new()
        .with("lspci -mm -nn -D", LSPCI)
        .with_output(
            "rpm -q --qf %{NAME}\\t%{VERSION}-%{RELEASE}\\t%{ARCH}\\n kernel kernel-core linux-firmware mt7xxx-firmware iwlwifi-mvm-firmware iwlwifi-dvm-firmware nvidia-gpu-firmware amd-gpu-firmware intel-gpu-firmware realtek-firmware atheros-firmware mesa-dri-drivers mesa-vulkan-drivers akmod-nvidia kmod-nvidia xorg-x11-drv-nvidia nvidia-driver microcode_ctl",
            3,
            "kernel-core\t7.3.3-200.fc44\tx86_64\nkernel-core\t7.3.4-200.fc44\tx86_64\nlinux-firmware\t20261019-1.fc44\tnoarch\npackage kmod-nvidia is not installed\nakmod-nvidia\t620.70.06-1.fc44\tx86_64\n",
            "",
        )
        .with("dkms status", "")
        .with("fwupdmgr get-devices --json", r#"{"Devices":[{"Name":"System Firmware","Vendor":"ASUSTeK COMPUTER INC.","Version":"786","Plugin":"uefi_capsule"},{"Name":"gpio","Plugin":"gpio"}]}"#)
        .with("fwupdmgr get-updates --json", FWUPD_UPDATES)
}

#[test]
fn detects_os_machine_and_cpu() {
    let root = fake_fedora_root();
    let runner = fedora_runner();
    let p = LinuxProbe::new(root.path(), &runner).scan();
    assert_eq!(p.os.distro_id.as_deref(), Some("fedora"));
    assert_eq!(p.os.version.as_deref(), Some("44"));
    assert_eq!(p.os.kernel_version.as_deref(), Some("7.3.3-200.fc44.x86_64"));
    assert_eq!(p.machine.manufacturer.as_deref(), Some("ASUSTeK COMPUTER INC."));
    assert_eq!(p.machine.family.as_deref(), Some("ASUS TUF Gaming F15"));
    assert_eq!(p.machine.sku, None);
    assert_eq!(p.firmware.bios_version.as_deref(), Some("FX506HF.312"));
    let cpu = p.cpu.as_ref().unwrap();
    assert!(cpu.model.as_deref().unwrap().contains("i5-11260H"));
    assert!(p.warnings.is_empty(), "{:?}", p.warnings);
}

#[test]
fn detects_gpu_wifi_bluetooth_with_drivers() {
    let root = fake_fedora_root();
    let runner = fedora_runner();
    let p = LinuxProbe::new(root.path(), &runner).scan();

    let gpu = p.components_of(ComponentCategory::Gpu).next().expect("gpu");
    assert_eq!((gpu.vendor_id.as_deref(), gpu.device_id.as_deref()), (Some("10de"), Some("25ad")));
    assert_eq!(gpu.product_name.as_deref(), Some("GA107 [GeForce RTX 2050]"));
    let d = gpu.driver.as_ref().unwrap();
    assert_eq!(d.version.as_deref(), Some("620.70.06"));
    assert!(!d.in_tree);
    assert_eq!(d.provider.as_deref(), Some("NVIDIA (open kernel module)"));

    let wifi = p.components_of(ComponentCategory::Wifi).next().expect("wifi");
    assert_eq!(wifi.device_id.as_deref(), Some("7961"));
    assert!(wifi.product_name.as_deref().unwrap().starts_with("MT7921"));
    let wd = wifi.driver.as_ref().unwrap();
    assert_eq!(wd.name.as_deref(), Some("mt7921e"));
    assert!(wd.in_tree);
    assert_eq!(wd.version.as_deref(), Some("7.3.3-200.fc44.x86_64"));

    let bt = p.components_of(ComponentCategory::Bluetooth).next().expect("bluetooth");
    assert_eq!(bt.bus, Bus::Usb);
    assert_eq!((bt.vendor_id.as_deref(), bt.device_id.as_deref()), (Some("13d3"), Some("3563")));
    assert_eq!(bt.driver.as_ref().unwrap().name.as_deref(), Some("btusb"));

    assert_eq!(p.components.len(), 3, "USB controller and keyboard must be excluded: {:?}", p.components);
}

#[test]
fn packages_firmware_and_modules() {
    let root = fake_fedora_root();
    let runner = fedora_runner();
    let p = LinuxProbe::new(root.path(), &runner).scan();
    let names: Vec<_> = p.packages.iter().map(|x| (x.name.as_str(), x.version.as_str())).collect();
    assert!(names.contains(&("kernel-core", "7.3.4-200.fc44")));
    assert!(names.contains(&("linux-firmware", "20261019-1.fc44")));
    assert!(!names.iter().any(|(n, _)| n.starts_with("package")));
    assert_eq!(p.firmware.devices.len(), 1, "devices without a version are skipped");
    assert_eq!(p.firmware.available_updates.len(), 1);
    assert_eq!(p.firmware.available_updates[0].device_name, "UEFI dbx");
    assert_eq!(p.firmware.available_updates[0].available_version, "20260707");
    assert_eq!(p.kernel_modules.iter().find(|m| m.name == "nvidia").unwrap().version.as_deref(), Some("620.70.06"));
}

#[test]
fn empty_root_degrades_gracefully() {
    let t = tempfile::tempdir().unwrap();
    let p = LinuxProbe::new(t.path(), &MockRunner::new()).scan();
    assert!(p.components.is_empty());
    assert!(p.cpu.is_none());
    assert!(p.os.distro_id.is_none());
    let probes: Vec<_> = p.warnings.iter().map(|w| w.probe.as_str()).collect();
    for expected in ["os-release", "kernel", "dmi", "cpu", "pci", "usb", "fwupd"] {
        assert!(probes.contains(&expected), "missing warning for {expected}: {probes:?}");
    }
}

#[test]
fn pci_names_fall_back_to_pci_ids() {
    let root = fake_fedora_root();
    write(root.path(), "usr/share/hwdata/pci.ids", "10de  NVIDIA Corporation\n\t25ad  GA107 [GeForce RTX 2050]\n14c3  MEDIATEK Corp.\n\t7961  MT7921 802.11ax PCI Express Wireless Network Adapter\n");
    let p = LinuxProbe::new(root.path(), &MockRunner::new()).scan();
    let gpu = p.components_of(ComponentCategory::Gpu).next().unwrap();
    assert_eq!(gpu.vendor_name.as_deref(), Some("NVIDIA Corporation"));
    assert!(p.warnings.iter().any(|w| w.probe == "lspci"));
}

#[test]
fn dkms_status_formats() {
    let e = parse_dkms_status(
        "nvidia/580.95.05, 6.17.4-200.fc43.x86_64, x86_64: installed\nnvidia, 470.256.02, 5.15.0-91-generic, x86_64: installed (WARNING! Diff between built and installed module!)\nv4l2loopback/0.13.2: added\n",
    );
    assert_eq!(e.len(), 3);
    assert_eq!((e[0].module.as_str(), e[0].version.as_str(), e[0].status.as_str()), ("nvidia", "580.95.05", "installed"));
    assert_eq!(e[0].kernel.as_deref(), Some("6.17.4-200.fc43.x86_64"));
    assert_eq!((e[1].version.as_str(), e[1].kernel.as_deref()), ("470.256.02", Some("5.15.0-91-generic")));
    assert_eq!((e[2].module.as_str(), e[2].status.as_str(), e[2].kernel.as_deref()), ("v4l2loopback", "added", None));
}

#[test]
fn dpkg_query_only_installed() {
    let p = parse_dpkg_query("linux-image-6.8.0-48-generic\t6.8.0-48.48\tamd64\tii \nlinux-image-6.8.0-45-generic\t6.8.0-45.45\tamd64\trc \nlinux-firmware\t20240318.git3b128b60-0ubuntu2.5\tall\tii \n");
    assert_eq!(p.len(), 2);
    assert_eq!(p[1].name, "linux-firmware");
}

#[test]
fn os_release_parsing_ubuntu() {
    let m = parse_os_release("NAME=\"Ubuntu\"\nVERSION_ID=\"24.04\"\nID=ubuntu\nID_LIKE=debian\nVERSION_CODENAME=noble\nPRETTY_NAME=\"Ubuntu 24.04.1 LTS\"\n");
    let os = os_info_from_release(&m, Some("6.8.0-48-generic".into()), "x86_64");
    assert_eq!(os.distro_id.as_deref(), Some("ubuntu"));
    assert_eq!(os.distro_like, vec!["debian".to_string()]);
    assert_eq!(os.version_codename.as_deref(), Some("noble"));
}

#[test]
fn pci_classification() {
    assert_eq!(classify_pci(0x030000), Some(ComponentCategory::Gpu));
    assert_eq!(classify_pci(0x030200), Some(ComponentCategory::Gpu));
    assert_eq!(classify_pci(0x028000), Some(ComponentCategory::Wifi));
    assert_eq!(classify_pci(0x020000), Some(ComponentCategory::Ethernet));
    assert_eq!(classify_pci(0x0c0330), None);
}

#[test]
fn version_changes_between_scans() {
    let root = fake_fedora_root();
    let runner = fedora_runner();
    let old = LinuxProbe::new(root.path(), &runner).scan();
    write(root.path(), "sys/module/nvidia/version", "620.73.04\n");
    write(root.path(), "proc/sys/kernel/osrelease", "7.3.5-200.fc44.x86_64\n");
    let new = LinuxProbe::new(root.path(), &runner).scan();
    let changes = diff_profiles(&old, &new);
    let nv = changes.iter().find(|c| c.name.contains("RTX 2050")).expect("gpu driver change");
    assert_eq!(nv.kind, ChangeKind::Updated);
    assert_eq!((nv.from.as_deref(), nv.to.as_deref()), (Some("620.70.06"), Some("620.73.04")));
    assert!(changes.iter().any(|c| c.subject == "kernel" && c.to.as_deref() == Some("7.3.5-200.fc44.x86_64")));
    assert!(diff_profiles(&new, &new).is_empty());
}

#[test]
fn matching_profile_is_minimal() {
    let root = fake_fedora_root();
    let runner = fedora_runner();
    let p = LinuxProbe::new(root.path(), &runner).scan();
    let m = to_matching_profile(&p);
    let json = serde_json::to_string(&m).unwrap();
    assert!(!json.contains("kernel_modules"));
    assert!(!json.contains("bios_date"));
    assert_eq!(m.machine_model.as_deref(), Some("ASUS TUF Gaming F15 FX506HF_FX506HF"));
    assert_eq!(m.components.len(), 3);
    assert_eq!(m.firmware_updates.len(), 1);
    assert!(m.packages.iter().any(|x| x.name == "linux-firmware"));
}
