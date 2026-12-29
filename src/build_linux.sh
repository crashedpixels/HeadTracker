#!/bin/bash
# Builds ../HeadControl-x86_64.AppImage. Needs curl and tar.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
work=${WORK:-$(mktemp -d)}
PY=https://github.com/astral-sh/python-build-standalone/releases/download/20261215/cpython-3.12.16%2B20261215-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz
PY_SUM=482ab7e324d42b0701f9ae88a8a86e9591b84a9a89d69e91d760796474609aad
AI=https://github.com/AppImage
fetch() { [ -f "$2" ] || { curl -sSLf -o "$2.part" "$1" && mv "$2.part" "$2"; }; }

cd "$work"
fetch "$PY" py.tgz
echo "$PY_SUM  py.tgz" | sha256sum -c -
fetch $AI/appimagetool/releases/download/1.9.1/appimagetool-x86_64.AppImage appimagetool
fetch $AI/type2-runtime/releases/download/20251108/runtime-x86_64 runtime
sha256sum -c - <<'S'
ed4ce84f0d9caff66f50bcca6ff6f35aae54ce8135408b3fa33abfc3cb384eb0  appimagetool
2fca8b443c92510f1483a883f60061ad09b46b978b2631c807cd873a47ec260d  runtime
S
chmod +x appimagetool

rm -rf AppDir && mkdir -p AppDir/app
tar xzf py.tgz -C AppDir
( cd AppDir/python
  rm -rf include share lib/pkgconfig lib/itcl* lib/thread* lib/libpython3.so
  find bin -mindepth 1 ! -name 'python3*' -delete
  rm -f bin/*-config
  cd lib/python3.12
  rm -rf test idlelib ensurepip site-packages/* pydoc_data turtledemo lib2to3 config-*
  find . -name __pycache__ -prune -exec rm -rf {} + )
cp "$here"/{app,engine,system_linux}.py AppDir/app/
AppDir/python/bin/python3 -m compileall -q --invalidation-mode unchecked-hash AppDir/python/lib/python3.12 AppDir/app
cp "$here/head-control.desktop" "$here/head-control.svg" AppDir/
cat > AppDir/AppRun <<'R'
#!/bin/sh
here=$(dirname "$(readlink -f "$0")")
exec "$here/python/bin/python3" -I -B "$here/app/run.py" "$@"
R
printf 'import sys, os\nsys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))\nimport app\napp.main()\n' > AppDir/app/run.py
chmod +x AppDir/AppRun
ARCH=x86_64 ./appimagetool --appimage-extract-and-run --no-appstream --runtime-file runtime AppDir "$here/../HeadControl-x86_64.AppImage"
