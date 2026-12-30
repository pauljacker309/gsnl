#!/bin/sh
# Server thử trên máy tính: nhận số liệu từ CP2B và in ra màn hình. Cần Docker. Bấm Ctrl+C để dừng.
# Không mã hóa, chỉ dùng trong mạng nội bộ hoặc Tailscale.
set -eu
code=${1:-cp2b-a01}
dir="$HOME/.gsnl-server-thu"
image=eclipse-mosquitto:2
umask 077
mkdir -p "$dir"
[ -f "$dir/mat-khau-$code" ] || openssl rand -hex 8 > "$dir/mat-khau-$code"
password=$(cat "$dir/mat-khau-$code")
reader=$(openssl rand -hex 16)

cat > "$dir/mosquitto.conf" <<'CONF'
listener 1883
allow_anonymous false
password_file /mosquitto/config/passwd
acl_file /mosquitto/config/acl
persistence true
persistence_location /mosquitto/data/
CONF
printf 'pattern write dien/%%u/#\nuser man-hinh\ntopic read dien/#\n' > "$dir/acl"

docker rm -f gsnl-server-thu >/dev/null 2>&1 || true
docker run -d --name gsnl-server-thu -p 1883:1883 -v "$dir":/nguon:ro -v gsnl-server-thu:/mosquitto/data "$image" sh -c "
  cp /nguon/mosquitto.conf /nguon/acl /mosquitto/config/ &&
  mosquitto_passwd -b -c /mosquitto/config/passwd '$code' '$password' &&
  mosquitto_passwd -b /mosquitto/config/passwd man-hinh '$reader' &&
  chown mosquitto:mosquitto /mosquitto/config/* && chmod 0700 /mosquitto/config/* &&
  exec mosquitto -c /mosquitto/config/mosquitto.conf" >/dev/null
trap 'docker rm -f gsnl-server-thu >/dev/null 2>&1' EXIT
trap 'exit 0' INT TERM

echo "Server thử đang chạy. Trên CP2B chạy: sudo gsnl-setup, rồi nhập:"
echo
echo "  Địa chỉ server: một trong các IP dưới đây"
{ ifconfig 2>/dev/null || ip -4 addr; } | sed -n 's/.*inet \([0-9.]*\).*/    \1/p' | grep -v ' 127\.' || true
echo "  Cổng:           1883"
echo "  Mã CP2B:        $code"
echo "  Mật khẩu:       $password"
echo
echo "Đang chờ số liệu..."
until docker exec gsnl-server-thu mosquitto_sub -h localhost -u man-hinh -P "$reader" -i man-hinh -c -q 1 \
  -t 'dien/#' -F '%I  %t  %p' 2>/dev/null; do sleep 1; done
