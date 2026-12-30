#!/bin/sh
# Đóng tất cả thành một file cài duy nhất: dist/cai-gsnl.sh. Thư viện đi kèm đều thuần Python.
set -eu
cd "$(dirname "$0")/../.."
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
export COPYFILE_DISABLE=1
plain=""
tar --version | grep -q bsdtar && plain="--no-xattrs --no-mac-metadata"

mkdir -p "$work/edge" dist
cp -R edge/gsnl edge/simulator "$work/edge/"
cp -R profiles "$work/"
cp deploy/cp2b/dong-ho.toml deploy/cp2b/gsnl.service "$work/"
python3 -m pip install --quiet --disable-pip-version-check --no-compile --target "$work/lib" \
  minimalmodbus==2.1.1 pyserial==3.5 paho-mqtt==2.1.0
rm -rf "$work/lib/bin"
find "$work" -name __pycache__ -prune -exec rm -rf {} +
if find "$work" -name '*.so' | grep -q .; then
  echo "Có thư viện biên dịch sẵn, sẽ không chạy trên CPU 32-bit" >&2
  exit 1
fi

{ cat deploy/cp2b/install.sh; tar $plain -czf - -C "$work" . | base64; } > dist/cai-gsnl.sh
ls -lh dist/cai-gsnl.sh
