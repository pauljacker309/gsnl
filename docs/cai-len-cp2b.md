# Cài và thử trên CP2B

## 1. Cài

Mở Terminal trong Cockpit (`https://IP-CUA-CP2B:9090`) hoặc SSH, rồi chạy:

```bash
curl -fLo cai-gsnl.sh https://github.com/pauljacker309/gsnl/releases/latest/download/cai-gsnl.sh && sudo sh cai-gsnl.sh
```

CP2B không có Internet thì tải file đó trên máy tính cùng mạng, chép sang bằng `scp cai-gsnl.sh admin@IP-CUA-CP2B:` rồi chạy `sudo sh cai-gsnl.sh`.

Chương trình chạy ngay và tự dò đồng hồ trên hai cổng RS485. Xem kết quả:

```bash
sudo gsnl-status
```

- Đồng hồ ở địa chỉ nhỏ, tốc độ 9600: thường thấy trong vòng một phút.
- Chưa có gì trên dây: dò hết mọi tốc độ mất khoảng 8 phút, rồi tự dò lại.
- Đồng hồ mới mắc thêm: thấy trong vòng một giờ, hoặc ngay nếu chạy `sudo systemctl restart gsnl`.
- Đồng hồ đã tìm thấy mà mất kết nối: vẫn nằm trong danh sách và báo `LỖI`.
- Đổi địa chỉ hoặc tháo hẳn đồng hồ: chạy `sudo gsnl-rescan` để quên và dò lại.

Mỗi đồng hồ có mã dạng `rs485-1-005`: cổng và địa chỉ của nó.

**Trước khi mắc chung dây:** mỗi đồng hồ phải có địa chỉ khác nhau và cùng tốc độ. AT-MPM mới đều là địa chỉ 1.

## 2. Nối về server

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

## 3. Thử mất mạng

Tắt server thử vài phút rồi chạy lại. Trong lúc tắt, `sudo gsnl-status` hiện số dòng chờ gửi tăng dần. Khi chạy lại, số chờ về 0 và server nhận đủ các phút bị thiếu.

## 4. Kiểm tra số đọc được

> Đấu dây trong tủ điện do người có chuyên môn làm, cắt điện trước. Không tháo dây thứ cấp CT khi mạch đang có tải.

So áp, dòng, công suất, kWh trong `sudo gsnl-status` với màn hình đồng hồ. Khớp rồi mới tin số kWh.

Nếu không nhận ra đồng hồ, dừng chương trình và đọc thử theo [kiem-tra-thiet-bi.md](kiem-tra-thiet-bi.md), từ mục 3. Bỏ qua phần cài đặt ở mục 2, và thay `.venv/bin/gsnl-read` bằng `sudo gsnl-read`:

```bash
sudo systemctl stop gsnl
```

Muốn đặt mã riêng cho đồng hồ, hoặc thử đường gửi bằng đồng hồ giả khi chưa đấu dây, xem các mẫu trong `/etc/gsnl/dong-ho.toml`.

## Khi có lỗi

| Hiện tượng | Làm gì |
|---|---|
| `sai mã CP2B hoặc mật khẩu` | Chạy lại `sudo gsnl-setup` |
| `không tới được server` | Kiểm tra địa chỉ, tường lửa của máy chạy server, Tailscale |
| `server chưa có chương trình nhận số liệu` | Server chưa chạy phần nhận. Số liệu được giữ lại |
| `không trả lời` | Kiểm tra dây A/B, địa chỉ, tốc độ baud, nguồn đồng hồ |
| `chưa nhận ra loại` | Đồng hồ chưa có điện áp vào, hoặc loại chưa hỗ trợ. Tự dò lại sau 5 phút |
| `trùng địa chỉ` | Tháo bớt, chỉ để một đồng hồ rồi đặt địa chỉ khác nhau |
| `cổng đang được chương trình khác dùng` | Tắt Node-RED, Neuron hoặc `gsnl-read` đang mở |
| Khác | `sudo journalctl -u gsnl -n 50` |

Gỡ cài đặt (giữ lại khai báo và số liệu chờ gửi):

```bash
sudo systemctl disable --now gsnl
```
