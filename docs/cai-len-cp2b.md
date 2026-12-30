# Cài và thử trên CP2B

Cần: file `cai-gsnl.sh` (tạo bằng `sh deploy/cp2b/build.sh`, nằm trong `dist/`). Không cần Internet trên CP2B.

## 1. Chép file sang CP2B

Trên máy tính **cùng mạng với CP2B** (Windows, Mac đều được), mở cửa sổ lệnh ở thư mục chứa file:

```bash
scp cai-gsnl.sh admin@IP-CUA-CP2B:
```

## 2. Cài

Mở Terminal trong Cockpit (`https://IP-CUA-CP2B:9090`) hoặc SSH, rồi chạy:

```bash
sudo sh cai-gsnl.sh
```

Chương trình chạy ngay với **2 đồng hồ giả**, để thử đường gửi khi chưa đấu dây. Xem kết quả:

```bash
sudo gsnl-status
```

Hai đồng hồ `thu-1`, `thu-2` phải là `OK`. Dòng Server báo chưa cài kết nối là đúng.

## 3. Nối về server

Chưa có server thật thì chạy server thử trên máy tính có Docker:

```bash
sh deploy/server-thu/chay.sh
```

Nó in ra địa chỉ, mã và mật khẩu. CP2B phải tới được máy đó: cùng mạng, hoặc cùng tài khoản Tailscale.

Trên CP2B:

```bash
sudo gsnl-setup
```

```bash
sudo systemctl restart gsnl
```

Trong vòng một phút, số liệu hiện trên màn hình server thử.

## 4. Thử mất mạng

Tắt server thử vài phút rồi chạy lại. Trong lúc tắt, `sudo gsnl-status` hiện số dòng chờ gửi tăng dần. Khi chạy lại, số chờ về 0 và server nhận đủ các phút bị thiếu.

## 5. Đổi sang đồng hồ thật

> Đấu dây trong tủ điện do người có chuyên môn làm, cắt điện trước. Không tháo dây thứ cấp CT khi mạch đang có tải.

Tạm dừng chương trình rồi đọc thử từng đồng hồ theo [kiem-tra-thiet-bi.md](kiem-tra-thiet-bi.md), từ mục 3. Bỏ qua phần cài đặt ở mục 2, và thay `.venv/bin/gsnl-read` bằng `sudo gsnl-read`:

```bash
sudo systemctl stop gsnl
```

Đọc đúng rồi thì khai báo, xóa khối đồng hồ giả:

```bash
sudo nano /etc/gsnl/dong-ho.toml
```

```bash
sudo systemctl restart gsnl
```

```bash
sudo gsnl-status
```

## Khi có lỗi

| Hiện tượng | Làm gì |
|---|---|
| `sai mã CP2B hoặc mật khẩu` | Chạy lại `sudo gsnl-setup` |
| `không tới được server` | Kiểm tra địa chỉ, tường lửa của máy chạy server, Tailscale |
| `server chưa có chương trình nhận số liệu` | Server chưa chạy phần nhận. Số liệu được giữ lại |
| `không trả lời` | Kiểm tra dây A/B, địa chỉ, tốc độ baud, nguồn đồng hồ |
| `cổng đang được chương trình khác dùng` | Tắt Node-RED, Neuron hoặc `gsnl-read` đang mở |
| Khác | `sudo journalctl -u gsnl -n 50` |

Gỡ cài đặt (giữ lại khai báo và số liệu chờ gửi):

```bash
sudo systemctl disable --now gsnl
```
