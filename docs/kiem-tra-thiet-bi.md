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

## 3. Tìm đúng tốc độ của AT-MPM

Vào thư mục chương trình và đặt sẵn tốc độ. Biến `S` được dùng trong **mọi lệnh** bên dưới, nên phải làm trong cùng một cửa sổ SSH:

```bash
cd ~/gsnl/edge && S="--port /dev/ttyS2 --baud 9600 --parity N"
```

```bash
.venv/bin/gsnl-read $S --unit 1 --profile at-mpm-i10
```

**Có bảng số** thì chuyển sang mục 4. Nếu không, thử mọi tốc độ. Tài liệu hãng không ghi tốc độ, nên lệnh này tự tìm (tối đa khoảng 1 phút) và tự đặt lại `S`:

```bash
for p in N E O; do for b in 9600 19200 4800 2400 38400 57600 115200; do S="--port /dev/ttyS2 --baud $b --parity $p"; echo "== $b $p"; .venv/bin/gsnl-read $S --unit 1 --profile at-mpm-i10 && break 2; done; done; echo "S=$S"
```

| Kết quả | Làm tiếp |
|---|---|
| Có bảng số | Ghi lại baud, parity ở dòng `S=`, sang mục 4 |
| Mọi tốc độ đều "Không trả lời" | Tắt nguồn, đổi hai dây A và B, chạy lại lệnh tìm tốc độ |
| Đổi dây vẫn không được | Địa chỉ có thể không phải 1: dò địa chỉ như bên dưới |
| "Có trả lời, nhưng đồng hồ từ chối đọc…" | Tốc độ ở dòng `==` ngay phía trên đã đúng, nhưng sai bảng thanh ghi. Bấm Ctrl+C, đặt lại `S` theo tốc độ đó và chép lại nguyên dòng lỗi |
| "Có tín hiệu nhưng không đọc được" ở mọi tốc độ | Chỉ để một đồng hồ trên dây, kiểm tra chỗ đấu nối |
| "Cổng đang được chương trình khác dùng" | Tắt Node-RED hoặc chương trình khác đang mở cổng |

Dò địa chỉ mất khoảng 1,5 phút cho mỗi tốc độ:

```bash
for b in 9600 19200; do S="--port /dev/ttyS2 --baud $b --parity N"; echo "== $b"; .venv/bin/gsnl-read $S --scan --profile at-mpm-i10 && break; done; echo "S=$S"
```

## 4. Đọc AT-MPM

Kiểm tra model:

```bash
.venv/bin/gsnl-read $S --unit 1 --raw 4 0x4E 2
```

- Hiện hai nhóm số: đồng hồ là **I20**, từ đây dùng `--profile at-mpm-i20`.
- "Đồng hồ từ chối": là **I10**.
- "Không trả lời": chưa kết luận được, chạy lại hoặc xem nhãn.

Đọc và ghi số vào bảng ở mục 7:

```bash
.venv/bin/gsnl-read $S --unit 1 --profile at-mpm-i10
```

Đo độ ổn định: để chạy 10 phút, bấm Ctrl+C, chép dòng tổng kết:

```bash
.venv/bin/gsnl-read $S --unit 1 --profile at-mpm-i10 --watch 5
```

## 5. Đọc Elite

Tháo AT-MPM, nối Elite vào RS485-1, rồi đặt lại tốc độ theo menu MODBUS của Elite:

```bash
S="--port /dev/ttyS2 --baud 9600 --parity N"
```

```bash
.venv/bin/gsnl-read $S --unit 2 --profile elite-modbus
```

| Kết quả | Làm tiếp |
|---|---|
| "Không trả lời" | So baud, parity, địa chỉ với menu MODBUS trên đồng hồ, rồi thử đổi A và B |
| "Đồng hồ cài đặt chưa đúng" | Đặt **Unit = None** trong menu MODBUS, lưu, đọc lại |
| "Đồng hồ từ chối đọc…" hoặc số vô lý | Chạy lệnh dưới đây và chép toàn bộ kết quả |

```bash
for r in "3 0x63 3" "3 0x64 2" "4 0x64 2" "3 0x64 90"; do echo "== $r"; .venv/bin/gsnl-read $S --unit 2 --raw $r; done
```

- `3 0x64 2` ra hai nhóm, nhóm sau gần `4366` là đúng khi điện áp khoảng 230V.
- `3 0x64 90` bị từ chối mà `3 0x64 2` được: đồng hồ không cho đọc liền qua vùng để trống, phải tách cụm trong profile.

Đo độ ổn định 10 phút, rồi Ctrl+C và chép dòng tổng kết:

```bash
.venv/bin/gsnl-read $S --unit 2 --profile elite-modbus --watch 5
```

## 6. Thử rút dây

Trong lúc `--watch` đang chạy, tháo giắc RS485 vài giây rồi cắm lại. Màn hình phải báo "Không trả lời", sau đó tự đọc lại được.

## 7. Ghi kết quả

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
