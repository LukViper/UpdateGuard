(() => {
  const RELEASES = "https://github.com/LukViper/UpdateGuard/releases/latest";
  const VERSION = "0.1.0";

  // Preferred asset names from `tauri build` / CI uploads. Falls back to the releases page.
  const ASSETS = {
    "windows-nsis": `UpdateGuard_${VERSION}_x64-setup.exe`,
    "windows-msi": `UpdateGuard_${VERSION}_x64_en-US.msi`,
    "linux-deb": `UpdateGuard_${VERSION}_amd64.deb`,
    "linux-rpm": `UpdateGuard-${VERSION}-1.x86_64.rpm`,
    "linux-appimage": `UpdateGuard_${VERSION}_amd64.AppImage`,
  };

  function detectPlatform() {
    const ua = navigator.userAgent.toLowerCase();
    const platform = (navigator.userAgentData && navigator.userAgentData.platform
      ? navigator.userAgentData.platform
      : navigator.platform || ""
    ).toLowerCase();
    if (platform.includes("win") || ua.includes("windows")) return "windows";
    if (platform.includes("linux") || ua.includes("linux")) return "linux";
    return "source";
  }

  function selectPlatform(name) {
    document.querySelectorAll(".tab").forEach((tab) => {
      const on = tab.dataset.platform === name;
      tab.setAttribute("aria-selected", on ? "true" : "false");
    });
    document.querySelectorAll(".panel").forEach((panel) => {
      const on = panel.id === `panel-${name}`;
      panel.hidden = !on;
    });
    const cta = document.getElementById("cta-primary");
    if (!cta) return;
    if (name === "windows") {
      cta.textContent = "Download for Windows";
      cta.href = "#download";
    } else if (name === "linux") {
      cta.textContent = "Download for Linux";
      cta.href = "#download";
    } else {
      cta.textContent = "Get the source";
      cta.href = "#download";
    }
  }

  function wireAssetLinks() {
    document.querySelectorAll("[data-asset]").forEach((anchor) => {
      const key = anchor.getAttribute("data-asset");
      const file = ASSETS[key];
      if (!file) return;
      anchor.href = `${RELEASES}/download/${file}`;
      // Direct asset URL from the latest GitHub release. Falls back to a 404
      // on the releases host until CI publishes that filename.
      anchor.setAttribute("data-expected-file", file);
    });
  }

  document.querySelectorAll(".tab").forEach((tab) => {
    tab.addEventListener("click", () => selectPlatform(tab.dataset.platform));
  });

  const initial = detectPlatform();
  selectPlatform(initial);
  wireAssetLinks();
})();
