"""Device registration, profile storage and version-change tracking."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import hash_token, new_device_token
from app.db.models import Device, DeviceUpdate, HardwareComponent, InstalledDriver, OperatingSystem, User, utcnow
from app.schemas.profile import MatchingProfile
from app.services.nlp import taxonomy as tx
from app.services.versioning import compare_versions, strip_arch


def register_device(db: Session, platform: str, app_version: str | None) -> tuple[Device, str]:
    token = new_device_token()
    user = User()
    db.add(user)
    db.flush()
    device = Device(user_id=user.id, token_hash=hash_token(token), platform=platform[:20], app_version=(app_version or "")[:40] or None)
    db.add(device)
    db.flush()
    return device, token


def _os_row(db: Session, p: MatchingProfile) -> OperatingSystem:
    o = p.os
    row = db.scalar(
        select(OperatingSystem).where(
            OperatingSystem.family == o.family,
            OperatingSystem.distro_id.is_(None) if o.distro_id is None else OperatingSystem.distro_id == o.distro_id,
            OperatingSystem.version.is_(None) if o.version is None else OperatingSystem.version == o.version,
            OperatingSystem.display_version.is_(None) if o.display_version is None else OperatingSystem.display_version == o.display_version,
            OperatingSystem.architecture == o.architecture,
        )
    )
    if row is None:
        row = OperatingSystem(family=o.family, name=o.name, distro_id=o.distro_id, version=o.version, display_version=o.display_version, architecture=o.architecture)
        db.add(row)
        db.flush()
    return row


def store_profile(db: Session, device: Device, profile: MatchingProfile) -> list[DeviceUpdate]:
    """Replaces the stored profile and returns pending updates that are now installed."""
    device.os = _os_row(db, profile)
    device.os_build = profile.os.build
    device.kernel_version = profile.os.kernel_version
    device.manufacturer = profile.machine_manufacturer
    device.model = profile.machine_model
    device.model_family = profile.machine_family
    device.bios_version = profile.bios_version
    device.cpu_model = profile.cpu_model
    device.matching_profile = profile.model_dump(mode="json")
    device.profile_updated_at = utcnow()

    device.components.clear()
    device.installed.clear()
    db.flush()
    for c in profile.components:
        model, family = tx.identify_component(c.category, c.bus, c.vendor_id, c.device_id, c.product_name)
        comp = HardwareComponent(
            category=c.category, bus=c.bus, vendor_name=c.vendor_name, product_name=c.product_name,
            pci_vendor_id=c.vendor_id, pci_device_id=c.device_id,
            subsystem_vendor_id=c.subsystem_vendor_id, subsystem_device_id=c.subsystem_device_id,
            model_key=model, family_key=family,
        )
        device.components.append(comp)
        if c.driver_name:
            device.installed.append(
                InstalledDriver(
                    component=comp, kind="driver", name=c.driver_name, version=c.driver_version,
                    normalized_version=c.driver_normalized_version, provider=c.driver_provider,
                    driver_date=c.driver_date, in_tree=c.driver_in_tree,
                )
            )
    for pkg in profile.packages:
        device.installed.append(InstalledDriver(kind="package", name=pkg.name, version=pkg.version))
    for mod in profile.dkms:
        device.installed.append(InstalledDriver(kind="dkms", name=mod.name, version=mod.version))
    db.flush()

    newly_installed = []
    for du in db.scalars(select(DeviceUpdate).where(DeviceUpdate.device_id == device.id, DeviceUpdate.status == "pending")):
        installed = installed_version(profile, du.release.component_type, du.component_label)
        if installed and at_least(du.release.component_type, installed, du.target_version):
            du.status = "installed"
            du.current_version = installed
            newly_installed.append(du)
    return newly_installed


def installed_version(profile: MatchingProfile, component_type: str, label: str | None = None) -> str | None:
    if component_type == "kernel":
        return profile.os.kernel_version
    if component_type == "linux-firmware":
        return next(iter(profile.package_versions("linux-firmware")), None)
    if component_type == "nvidia-driver":
        gpu = next((c for c in profile.components_of("gpu") if c.vendor_id == "10de" and (c.driver_normalized_version or c.driver_version)), None)
        return (gpu.driver_normalized_version or gpu.driver_version) if gpu else None
    if component_type == "windows-cumulative":
        return profile.os.build
    if component_type == "windows-feature":
        return profile.os.display_version
    if component_type == "system-firmware":
        hint = next((f for f in profile.firmware_updates if f.device_name == label), None)
        return hint.current_version if hint else profile.bios_version
    return None


def at_least(component_type: str, installed: str, target: str) -> bool:
    try:
        if component_type == "windows-feature":
            return installed.upper() >= target.upper()
        if component_type == "kernel":
            return compare_versions(strip_arch(installed), strip_arch(target)) >= 0
        return compare_versions(installed, target) >= 0
    except (ValueError, TypeError):
        return False
