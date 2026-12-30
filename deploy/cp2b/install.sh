#!/bin/sh
# Cài chương trình đọc đồng hồ lên CP2B. Chạy lại để nâng cấp: không đụng tới khai báo và số liệu đang chờ.
set -eu

if [ "$(id -u)" != 0 ]; then
  echo "Hãy chạy với sudo: sudo sh $0" >&2
  exit 1
fi
if ! python3 -c 'import sys, sqlite3; sys.exit(sys.version_info < (3, 12))' 2>/dev/null; then
  echo "Cần Python 3.12 trở lên (Ubuntu 24.04 có sẵn). Chưa cài gì." >&2
  exit 1
fi

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
sed '1,/^__DU_LIEU__$/d' "$0" | base64 -d | tar -xzf - -C "$work" --no-same-owner
[ -f "$work/edge/gsnl/main.py" ] || { echo "File cài bị hỏng khi chép, hãy chép lại." >&2; exit 1; }

id gsnl >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin gsnl

systemctl stop gsnl 2>/dev/null || true
rm -rf /opt/gsnl.moi && mkdir -p /opt/gsnl.moi
cp -R "$work/edge" "$work/profiles" "$work/lib" /opt/gsnl.moi/
chmod -R u=rwX,go=rX /opt/gsnl.moi
rm -rf /opt/gsnl && mv /opt/gsnl.moi /opt/gsnl

install -d -m 755 -o root -g gsnl /etc/gsnl
[ -f /etc/gsnl/dong-ho.toml ] || install -m 644 "$work/dong-ho.toml" /etc/gsnl/dong-ho.toml
install -d -m 750 -o gsnl -g gsnl /var/lib/gsnl

command_file() {
  cat > "/usr/local/bin/$1" <<EOF
#!/bin/sh
$3
export PYTHONPATH=/opt/gsnl/edge:/opt/gsnl/lib PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
exec $4/usr/bin/python3 -P -m $2 "\$@"
EOF
  chmod 755 "/usr/local/bin/$1"
}
need_sudo="[ \"\$(id -u)\" = 0 ] || { echo \"Hãy chạy: sudo \$(basename \"\$0\")\" >&2; exit 1; }"
command_file gsnl-gateway gsnl.main "" ""
command_file gsnl-read gsnl.views.read_cli "" ""
command_file gsnl-setup gsnl.views.setup_cli "$need_sudo" ""
# Chạy bằng người dùng gsnl, để không tạo file dữ liệu mà chương trình chính không ghi được.
command_file gsnl-status gsnl.views.status_cli "$need_sudo" "runuser -u gsnl -- "

install -m 644 "$work/gsnl.service" /etc/systemd/system/gsnl.service
systemctl daemon-reload
systemctl enable gsnl >/dev/null 2>&1
systemctl restart gsnl

cat <<'EOF'

Đã cài xong, chương trình đang chạy với 2 đồng hồ giả.

  sudo gsnl-status                     xem đã đọc và gửi được gì
  sudo gsnl-setup                      nhập kết nối server
  sudo nano /etc/gsnl/dong-ho.toml     khai báo đồng hồ thật
  sudo journalctl -u gsnl -f           xem nhật ký
EOF
exit 0
__DU_LIEU__
