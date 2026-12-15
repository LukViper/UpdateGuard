(() => {
  const REPO = "LukViper/UpdateGuard";
  const RELEASES_API = `https://api.github.com/repos/${REPO}/releases/latest`;
  const RELEASES_PAGE = `https://github.com/${REPO}/releases`;
  const REPO_PAGE = `https://github.com/${REPO}`;
  const VERSION = "0.1.1";

  // Preferred asset names from `tauri build` / CI uploads.
  const ASSETS = {
    "windows-nsis": `UpdateGuard_${VERSION}_x64-setup.exe`,
    "windows-msi": `UpdateGuard_${VERSION}_x64_en-US.msi`,
    "linux-deb": `UpdateGuard_${VERSION}_amd64.deb`,
    "linux-rpm": `UpdateGuard-${VERSION}-1.x86_64.rpm`,
    "linux-appimage": `UpdateGuard_${VERSION}_amd64.AppImage`,
  };

  function detectPlatform() {
    const ua = navigator.userAgent.toLowerCase();
    const platform = (
      navigator.userAgentData && navigator.userAgentData.platform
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
      panel.hidden = panel.id !== `panel-${name}`;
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

  function setUnavailable(anchor, reason) {
    anchor.classList.add("btn-disabled");
    anchor.setAttribute("aria-disabled", "true");
    anchor.removeAttribute("href");
    anchor.dataset.unavailable = "true";
    const label = anchor.textContent.trim();
    anchor.textContent = `${label} — unavailable`;
    anchor.title = reason;
  }

  function showBanner(build) {
    const host = document.getElementById("download");
    if (!host || document.getElementById("release-banner")) return;
    const banner = document.createElement("p");
    banner.id = "release-banner";
    banner.className = "release-banner";
    build(banner);
    const head = host.querySelector(".section-head");
    if (head) head.insertAdjacentElement("afterend", banner);
    else host.prepend(banner);
  }

  function appendLink(parent, href, label) {
    const a = document.createElement("a");
    a.href = href;
    a.textContent = label;
    parent.appendChild(a);
  }

  async function wireAssetLinks() {
    const anchors = [...document.querySelectorAll("[data-asset]")];
    let release = null;
    try {
      const res = await fetch(RELEASES_API, {
        headers: { Accept: "application/vnd.github+json" },
      });
      if (res.ok) {
        release = await res.json();
      }
    } catch {
      // Network or CORS failures: treat as no release.
    }

    const byName = new Map();
    if (release && Array.isArray(release.assets)) {
      for (const asset of release.assets) {
        byName.set(asset.name, asset.browser_download_url);
      }
    }

    if (!release || byName.size === 0) {
      showBanner((banner) => {
        banner.append("No published installers yet. Use ");
        appendLink(banner, REPO_PAGE, "source on GitHub");
        banner.append(" or the build scripts, or check the ");
        appendLink(banner, RELEASES_PAGE, "releases page");
        banner.append(" once CI publishes packages.");
      });
      anchors.forEach((anchor) => {
        setUnavailable(anchor, "No GitHub Release assets have been published yet.");
        anchor.addEventListener("click", (event) => {
          event.preventDefault();
          window.location.href = RELEASES_PAGE;
        });
      });
      return;
    }

    showBanner((banner) => {
      banner.append("Latest release: ");
      const strong = document.createElement("strong");
      strong.textContent = release.tag_name || release.name || "latest";
      banner.appendChild(strong);
      banner.append(". Links below go to verified assets from GitHub Releases.");
    });

    anchors.forEach((anchor) => {
      const key = anchor.getAttribute("data-asset");
      const preferred = ASSETS[key];
      let url = preferred ? byName.get(preferred) : null;

      // Fuzzy match if the exact Tauri filename differs slightly.
      if (!url && preferred) {
        const stem = preferred.replace(/\.(exe|msi|deb|rpm|AppImage)$/i, "").toLowerCase();
        for (const [name, downloadUrl] of byName) {
          if (name.toLowerCase().includes(stem.slice(0, 12)) || name.toLowerCase().includes("updateguard")) {
            if (
              (key.includes("nsis") && /\.exe$/i.test(name) && /setup/i.test(name)) ||
              (key.includes("msi") && /\.msi$/i.test(name)) ||
              (key.includes("deb") && /\.deb$/i.test(name)) ||
              (key.includes("rpm") && /\.rpm$/i.test(name)) ||
              (key.includes("appimage") && /\.AppImage$/i.test(name))
            ) {
              url = downloadUrl;
              break;
            }
          }
        }
      }

      if (url) {
        anchor.href = url;
        anchor.removeAttribute("aria-disabled");
        anchor.classList.remove("btn-disabled");
      } else {
        setUnavailable(anchor, `Asset not in ${release.tag_name}. Open the releases page for available files.`);
        anchor.addEventListener("click", (event) => {
          event.preventDefault();
          window.location.href = release.html_url || RELEASES_PAGE;
        });
      }
    });
  }

  document.querySelectorAll(".tab").forEach((tab) => {
    tab.addEventListener("click", () => selectPlatform(tab.dataset.platform));
  });

  selectPlatform(detectPlatform());
  wireAssetLinks();
})();
