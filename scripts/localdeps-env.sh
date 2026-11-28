# Source this to build/run the desktop app against WebKitGTK/GTK development files
# extracted (without root) into .localdeps/root by scripts/fetch-localdeps.sh.
# Not needed when webkit2gtk4.1-devel (Fedora) / libwebkit2gtk-4.1-dev (Ubuntu) is installed.
_UG_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")/.." && pwd)/.localdeps/root"
export PKG_CONFIG_SYSROOT_DIR="$_UG_ROOT"
export PKG_CONFIG_PATH="$_UG_ROOT/usr/lib64/pkgconfig:$_UG_ROOT/usr/share/pkgconfig"
export LIBRARY_PATH="$_UG_ROOT/usr/lib64${LIBRARY_PATH:+:$LIBRARY_PATH}"
export LD_LIBRARY_PATH="$_UG_ROOT/usr/lib64${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export RUSTFLAGS="${RUSTFLAGS:-} -L native=$_UG_ROOT/usr/lib64"
