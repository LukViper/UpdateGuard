"""Mirror of `sysprobe::matching::MatchingProfile` (crates/sysprobe/src/matching.rs)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Category = Literal["gpu", "wifi", "bluetooth", "ethernet", "chipset", "audio", "storage", "other"]
BusType = Literal["pci", "usb", "platform", "unknown"]

_HEX4 = r"^[0-9a-f]{4}$"


class MatchingOs(BaseModel):
    model_config = ConfigDict(extra="ignore")
    family: Literal["linux", "windows", "other"]
    name: str | None = Field(default=None, max_length=200)
    distro_id: str | None = Field(default=None, max_length=50)
    distro_like: list[str] = Field(default_factory=list, max_length=10)
    version: str | None = Field(default=None, max_length=50)
    version_codename: str | None = Field(default=None, max_length=50)
    display_version: str | None = Field(default=None, max_length=100)
    build: str | None = Field(default=None, max_length=60)
    edition: str | None = Field(default=None, max_length=100)
    kernel_version: str | None = Field(default=None, max_length=100)
    architecture: str = Field(max_length=20)


class MatchingComponent(BaseModel):
    model_config = ConfigDict(extra="ignore")
    category: Category
    bus: BusType = "unknown"
    vendor_name: str | None = Field(default=None, max_length=200)
    product_name: str | None = Field(default=None, max_length=300)
    vendor_id: str | None = Field(default=None, pattern=_HEX4)
    device_id: str | None = Field(default=None, pattern=_HEX4)
    subsystem_vendor_id: str | None = Field(default=None, pattern=_HEX4)
    subsystem_device_id: str | None = Field(default=None, pattern=_HEX4)
    driver_name: str | None = Field(default=None, max_length=200)
    driver_version: str | None = Field(default=None, max_length=100)
    driver_normalized_version: str | None = Field(default=None, max_length=100)
    driver_provider: str | None = Field(default=None, max_length=200)
    driver_date: str | None = Field(default=None, max_length=20)
    driver_in_tree: bool = False


class MatchingPackage(BaseModel):
    name: str = Field(max_length=200)
    version: str = Field(max_length=100)


class FirmwareUpdateHint(BaseModel):
    model_config = ConfigDict(extra="ignore")
    device_name: str = Field(max_length=200)
    vendor: str | None = Field(default=None, max_length=200)
    current_version: str | None = Field(default=None, max_length=100)
    available_version: str = Field(max_length=100)
    summary: str | None = Field(default=None, max_length=500)
    release_date: str | None = None
    details_url: str | None = Field(default=None, max_length=500)
    source: str = Field(max_length=100)


class MatchingProfile(BaseModel):
    model_config = ConfigDict(extra="ignore")
    schema_version: int = Field(ge=1)
    scanned_at: datetime
    os: MatchingOs
    machine_manufacturer: str | None = Field(default=None, max_length=200)
    machine_model: str | None = Field(default=None, max_length=200)
    machine_family: str | None = Field(default=None, max_length=200)
    bios_version: str | None = Field(default=None, max_length=100)
    cpu_vendor: str | None = Field(default=None, max_length=100)
    cpu_model: str | None = Field(default=None, max_length=200)
    components: list[MatchingComponent] = Field(default_factory=list, max_length=100)
    packages: list[MatchingPackage] = Field(default_factory=list, max_length=200)
    dkms: list[MatchingPackage] = Field(default_factory=list, max_length=50)
    firmware_updates: list[FirmwareUpdateHint] = Field(default_factory=list, max_length=50)
    # Optional Secure Boot state for UEFI dbx applicability (None = unknown / not probed).
    secure_boot_enabled: bool | None = None

    def components_of(self, category: str) -> list[MatchingComponent]:
        return [c for c in self.components if c.category == category]

    def package_versions(self, name: str) -> list[str]:
        return [p.version for p in self.packages if p.name == name]
