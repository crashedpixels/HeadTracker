#!/bin/bash
# Builds ../HeadControl.exe on Linux, using a Windows Python under Wine.
# Needs curl, tar, Python 3 and wine64.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
work=${WORK:-$(mktemp -d)}
PY=https://github.com/astral-sh/python-build-standalone/releases/download/20261215/cpython-3.12.16%2B20261215-x86_64-pc-windows-msvc-install_only_stripped.tar.gz
PY_SUM=51ce1061f62891598a63d3adefd55d4e6381ac82f2d2dbc7fe352511789831da
cd "$work"
[ -f py.tgz ] || curl -sSLf -o py.tgz "$PY"
echo "$PY_SUM  py.tgz" | sha256sum -c -
[ -d python ] || tar xzf py.tgz
# ViGEmClient.dll (MIT licence) comes from the vgamepad package.
if [ ! -f ViGEmClient.dll ]; then
    mkdir -p vg
    python3 -m pip download -q --no-deps --no-binary :all: --no-build-isolation -d vg vgamepad==0.2.0
    tar xzf vg/vgamepad-0.2.0.tar.gz -C vg
    cp vg/vgamepad-0.2.0/vgamepad/win/vigem/client/x64/ViGEmClient.dll .
fi
# Wine 9 crashes with some environment variables, so start it with a clean set.
win() {
    env -i PATH=/usr/bin:/bin HOME="$work" LANG=C.UTF-8 WINEPREFIX="$work/pfx" WINEDEBUG=-all \
        WINEDLLOVERRIDES="mscoree,mshtml=" https_proxy="${HTTPS_PROXY:-}" \
        PIP_CERT="${SSL_CERT_FILE:+Z:$SSL_CERT_FILE}" \
        /usr/lib/wine/wine64 python/python.exe "$@" < /dev/null 2>&1 | cat
}
win -m pip install -q --no-warn-script-location pyinstaller==6.*
rm -rf stage dist && mkdir stage
cp "$here"/{app,engine,system_windows}.py "$here/head-control.ico" ViGEmClient.dll stage/
win -m PyInstaller --noconfirm --clean --onefile --windowed --name HeadControl \
    --icon "Z:$work/stage/head-control.ico" --add-binary "Z:$work/stage/ViGEmClient.dll;." \
    --hidden-import system_windows --exclude-module system_linux \
    --distpath dist --workpath build --specpath build_spec \
    --paths stage stage/app.py | tail -4
cp dist/HeadControl.exe "$here/../HeadControl.exe"
