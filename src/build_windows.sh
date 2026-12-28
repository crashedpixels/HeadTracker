#!/bin/bash
# Builds ../HeadControl.exe, on Windows (Git Bash) or on Linux with Wine.
# Needs curl and tar, plus wine64 on Linux.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
work=${WORK:-$(mktemp -d)}
case "$(uname -s)" in MINGW*|MSYS*) windows=1 ;; *) windows= ;; esac
PY=https://github.com/astral-sh/python-build-standalone/releases/download/20261215/cpython-3.12.16%2B20261215-x86_64-pc-windows-msvc-install_only_stripped.tar.gz
VG=https://files.pythonhosted.org/packages/06/a5/990701a89ea8d7528a269c2be1ba71d888de38a762a1b0f8d8eae4c2be62/vgamepad-0.2.0.tar.gz
VG_SUM=6ac247e6441e194a0277b46f6f9abc02d7995de5ed8dc495b67eddd214364a88
PY_SUM=51ce1061f62891598a63d3adefd55d4e6381ac82f2d2dbc7fe352511789831da
mkdir -p "$work" && cd "$work"
[ -f py.tgz ] || curl -sSLf -o py.tgz "$PY"
echo "$PY_SUM  py.tgz" | sha256sum -c -
[ -d python ] || tar xzf py.tgz
# ViGEmClient.dll (MIT license) comes from the vgamepad package. It is only unpacked:
# installing that package on Windows would also start a driver installer.
[ -f vg.tgz ] || curl -sSLf -o vg.tgz "$VG"
echo "$VG_SUM  vg.tgz" | sha256sum -c -
tar xzf vg.tgz --strip-components=6 vgamepad-0.2.0/vgamepad/win/vigem/client/x64/ViGEmClient.dll
# Wine 9 crashes with some environment variables, so start it with a clean set.
win() {
    if [ "$windows" ]; then python/python.exe "$@" 2>&1; return; fi
    env -i PATH=/usr/bin:/bin HOME="$work" LANG=C.UTF-8 WINEPREFIX="$work/pfx" WINEDEBUG=-all \
        WINEDLLOVERRIDES="mscoree,mshtml=" https_proxy="${HTTPS_PROXY:-}" \
        PIP_CERT="${SSL_CERT_FILE:+Z:$SSL_CERT_FILE}" \
        /usr/lib/wine/wine64 python/python.exe "$@" < /dev/null 2>&1 | cat
}
win -m pip install -q --no-warn-script-location pyinstaller==6.*
if [ "$windows" ]; then top=$(cygpath -m "$work"); else top="Z:$work"; fi
rm -rf stage dist && mkdir stage
cp "$here"/{app,engine,system_windows}.py "$here/head-control.ico" ViGEmClient.dll stage/
win -m PyInstaller --noconfirm --clean --onefile --windowed --name HeadControl \
    --icon "$top/stage/head-control.ico" --add-binary "$top/stage/ViGEmClient.dll;." \
    --hidden-import system_windows --exclude-module system_linux \
    --distpath dist --workpath build --specpath build_spec \
    --paths stage stage/app.py | tail -4
cp dist/HeadControl.exe "$here/../HeadControl.exe"
