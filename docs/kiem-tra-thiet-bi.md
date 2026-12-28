# Thử đọc đồng hồ thật bằng CP2B

Mục đích: chắc chắn đọc đúng 1 AT-MPM và 1 Elite trước khi làm tiếp. Lệnh `gsnl-read` **chỉ đọc**, không đổi cài đặt đồng hồ.

> **An toàn:** đấu dây trong tủ điện phải do người có chuyên môn làm và phải cắt điện trước. Không tháo dây thứ cấp của biến dòng (CT) khi mạch đang có tải.

## 1. Chuẩn bị

- CP2B đã bật, nối cùng mạng với máy tính, biết địa chỉ IP.
- Đổi mật khẩu mặc định của `admin` và `root` trên CP2B.
- Đồng hồ Elite phải là model **103, 303 hoặc 307**. Trong menu MODBUS đặt Baud 9600, Parity None, Stop 1, **Unit None**, địa chỉ khác AT-MPM, ví dụ 2.
- Chụp nhãn AT-MPM, xem là **I10 hay I20**.

| Dây | Chân trên CP2B | Cổng trong Linux |
|---|---|---|
| RS485-1 A, B | 7, 8 | `/dev/ttyS2` |
| RS485-2 A, B | 9, 10 | `/dev/ttyS1` |

Thử **từng đồng hồ một** trên RS485-1. AT-MPM mặc định đều là địa chỉ 1.

## 2. Chép chương trình sang CP2B

Trên máy Mac, thay `<IP>` bằng địa chỉ CP2B:

```bash
rsync -a --exclude .venv --exclude .git --exclude .superpowers ~/Project/gsnl/ admin@<IP>:gsnl/
```

Vào CP2B:

```bash
ssh admin@<IP>
```

Cài đặt trên CP2B:

```bash
sudo apt install -y python3-venv && sudo usermod -aG dialout admin
```

```bash
cd ~/gsnl/edge && python3 -m venv .venv && .venv/bin/pip install -e . httpx
```

Đăng xuất rồi vào lại để quyền `dialout` có hiệu lực. Nếu Node-RED đang dùng cổng thì tắt trước bằng `sudo systemctl stop nodered`.

## 3. Thử AT-MPM

```bash
cd ~/gsnl/edge && .venv/bin/gsnl-read --port /dev/ttyS2 --unit 1 --profile at-mpm-i10
```

Không trả lời thì thử lần lượt các tốc độ, vì tài liệu hãng không ghi:

```bash
for b in 9600 19200 4800 38400 2400 57600 115200; do echo "== $b"; .venv/bin/gsnl-read --port /dev/ttyS2 --baud $b --unit 1 --profile at-mpm-i10 && break; done
```

Vẫn không được thì đổi hai dây A và B, rồi dò mọi địa chỉ (khoảng 30 giây):

```bash
.venv/bin/gsnl-read --port /dev/ttyS2 --scan --profile at-mpm-i10
```

Kiểm tra model I20 (đọc được là I20, từ đó dùng `--profile at-mpm-i20`):

```bash
.venv/bin/gsnl-read --port /dev/ttyS2 --unit 1 --raw 4 0x4E 2
```

## 4. Thử Elite

```bash
.venv/bin/gsnl-read --port /dev/ttyS2 --unit 2 --profile elite-modbus
```

Nếu có trả lời nhưng lỗi, hoặc số vô lý, chạy bốn lệnh sau và chép lại kết quả:

```bash
for r in "3 0x63 3" "3 0x64 2" "4 0x64 2" "3 0x64 90"; do echo "== $r"; .venv/bin/gsnl-read --port /dev/ttyS2 --unit 2 --raw $r; done
```

- `3 0x64 2` ra hai số, số sau quanh `4366` là đúng khi điện áp khoảng 230V.
- `3 0x64 90` lỗi mà `3 0x64 2` được: đồng hồ không cho đọc liền qua vùng để trống, phải tách cụm.

## 5. Đo độ ổn định

Chạy 10 phút rồi bấm Ctrl+C, chép dòng tổng kết cuối cùng:

```bash
.venv/bin/gsnl-read --port /dev/ttyS2 --unit 1 --profile at-mpm-i10 --watch 5
```

## 6. Ghi kết quả

So với màn hình đồng hồ hoặc ampe kìm, đọc gần như cùng lúc.

| | AT-MPM đọc được | AT-MPM thực tế | Elite đọc được | Elite thực tế |
|---|---|---|---|---|
| Điện áp L1 (`u_l1`) | | | | |
| Dòng L1 (`i_l1`) | | | | |
| Công suất tổng (`p_total`) | | | | |
| kWh (`ea_import`) | | | | |
| Serial | | | | |

| Việc | Kết quả |
|---|---|
| Model AT-MPM (I10 hay I20) | |
| Baud, parity của AT-MPM | |
| Lệnh cài đặt ở mục 2 có lỗi không | |
| Bốn lệnh `--raw` của Elite (nếu phải chạy) | |
| Dòng tổng kết sau 10 phút, AT-MPM | |
| Dòng tổng kết sau 10 phút, Elite | |

**Dòng hoặc kWh sai theo một tỉ lệ cố định** thường do dòng sơ cấp CT đặt sai trên đồng hồ. **Công suất âm** thường do kẹp CT ngược chiều.
