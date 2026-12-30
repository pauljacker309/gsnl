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
config=/etc/gsnl/dong-ho.toml
# File mẫu của bản 0.1.0 chỉ có đồng hồ giả. Chưa ai sửa thì thay bằng mẫu tự dò.
old_sample=d3d4f4cdf27a682b70e08cf8b65b6b9874665afd9964d3add672f5b9272f9125
if [ ! -f "$config" ] || [ "$(sha256sum "$config" | cut -d' ' -f1)" = "$old_sample" ]; then
  install -m 644 "$work/dong-ho.toml" "$config"
fi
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
command_file gsnl-forget gsnl.views.rescan_cli "$need_sudo" "runuser -u gsnl -- "
cat > /usr/local/bin/gsnl-rescan <<'EOF'
#!/bin/sh
[ "$(id -u)" = 0 ] || { echo "Hãy chạy: sudo gsnl-rescan" >&2; exit 1; }
systemctl stop gsnl
gsnl-forget
systemctl start gsnl
EOF
chmod 755 /usr/local/bin/gsnl-rescan

install -m 644 "$work/gsnl.service" /etc/systemd/system/gsnl.service
systemctl daemon-reload
systemctl enable gsnl >/dev/null 2>&1
systemctl restart gsnl

cat <<'EOF'

Đã cài xong. Chương trình đang chạy và tự dò đồng hồ trên hai cổng RS485.

  sudo gsnl-status       xem đã tìm thấy và đọc được gì
  sudo gsnl-setup        nhập kết nối máy chủ
  sudo gsnl-rescan       quên hết và dò lại từ đầu
  sudo journalctl -u gsnl -f     xem nhật ký
EOF
exit 0
__DU_LIEU__
