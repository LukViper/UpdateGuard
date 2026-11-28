#!/usr/bin/env bash
# Fedora only: downloads WebKitGTK/GTK development packages and extracts them into
# .localdeps/root without root privileges, for machines where `sudo dnf install` is not
# possible. Prefer installing the packages system-wide (see README).
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p .localdeps/rpms .localdeps/root
dnf download --resolve --arch x86_64 --arch noarch --destdir .localdeps/rpms \
  webkit2gtk4.1-devel javascriptcoregtk4.1-devel gtk3-devel libsoup3-devel librsvg2-devel
cd .localdeps/root
for f in ../rpms/*.rpm; do rpm2cpio "$f" | cpio -idm --quiet 2>/dev/null || true; done
# Point development symlinks at libraries that are already installed system-wide.
cd usr/lib64
find . -maxdepth 1 -type l | while read -r l; do
  if [ ! -e "$l" ]; then
    t="$(basename "$(readlink "$l")")"
    [ -e "/usr/lib64/$t" ] && ln -sf "/usr/lib64/$t" "$l"
  fi
done
rm -rf ../../../rpms
echo "Done. Run: source scripts/localdeps-env.sh"
