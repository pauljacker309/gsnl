# Thiết kế: CP2B gửi số liệu về server

Trạng thái: đã duyệt hướng CP2B gửi về server cloud, ngày 28/12/2026.

## 1. Mục tiêu

CP2B đặt tại xưởng chỉ **đọc đồng hồ và gửi đi**. Server của mình **nhận, lưu và chạy webapp**. Bắt đầu với một CP2B, sau này thêm CP2B mà không sửa thiết kế.

**Có trong bản này**
- Đọc đồng hồ khác hãng qua RS485. Hai mẫu đầu: Antin AT-MPM và Secure Elite 103/303/307.
- Mất mạng vẫn thu số liệu, có mạng lại thì gửi bù, không mất và không trùng.
- Xem số hiện tại, biểu đồ, báo cáo kWh, cảnh báo, xuất CSV trên web.
- Thêm thiết bị và đổi cấu hình trên web, CP2B tự nhận.
- Phân quyền theo khu.

**Không có trong bản này:** webapp trên CP2B, điều khiển thiết bị, tính tiền điện, gửi cảnh báo qua email hoặc Telegram, đăng nhập hai lớp, cập nhật phần mềm CP2B từ xa, server dự phòng tự chuyển.

## 2. Kiến trúc

```
        TẠI XƯỞNG                                    SERVER CỦA MÌNH
┌──────────────────────────────────┐          ┌───────────────────────────────┐
│ AT-MPM ─┐                        │          │  caddy (HTTPS)                │
│ Elite  ─┼RS485─> gsnl-collector  │          │    ├─ webapp                  │
│ ...    ─┘             │          │          │    └─ api ────> PostgreSQL    │
│                    SQLite        │  HTTPS   │         ▲            ▲        │
│                       │          │ ───────> │         │         worker      │ <── Trình duyệt
│                   gsnl-sync ─────┼──────────┼─────────┘                     │
└───────────── CP2B ───────────────┘          └───────────────────────────────┘
```

**CP2B luôn là bên gọi trước.** Không phải mở cổng vào xưởng, nên dùng được mạng nội bộ, Internet hoặc 4G.

| Nơi | Dịch vụ | Việc | Công nghệ |
|---|---|---|---|
| CP2B | `gsnl-collector` | Đọc, dịch số, tính kWh, xét ngưỡng, ghi SQLite | Python 3.12, minimalmodbus |
| CP2B | `gsnl-sync` | Gửi số liệu, nhận cấu hình và lệnh | Python 3.12 |
| Server | `api` | Nhận số liệu, phục vụ webapp | Python 3.12, FastAPI |
| Server | `worker` | Việc định kỳ, cảnh báo CP2B mất liên lạc | Python 3.12 |
| Server | `postgres` | Lưu lâu dài | PostgreSQL 16 |
| Server | `caddy` + webapp | HTTPS và giao diện | React, Vite, TypeScript, ECharts |

### Ai giữ gì?

| | CP2B | Server |
|---|---|---|
| Số liệu | Tạm, 30 ngày | **Lâu dài** |
| Cấu hình thiết bị | Bản sao | **Bản chính** |
| Người dùng, webapp | Không có | **Có** |
| Mở cổng RS485 | **Chỉ `gsnl-collector`** | Không |

Trên CP2B chỉ còn vài lệnh cho kỹ thuật viên dùng qua SSH: `gsnl-setup` (kết nối server), `gsnl-read` (đọc thử một đồng hồ), `gsnl-status` (tình trạng đọc và gửi).

### Các cách đã cân nhắc

| Cách | Kết luận |
|---|---|
| **CP2B lưu tạm rồi gửi qua HTTPS, server tự làm** | **Chọn.** Trả lời HTTP chính là xác nhận đã lưu, ít thành phần phải vận hành |
| MQTT thay HTTPS | Hợp khi cần đẩy tức thời hoặc rất nhiều CP2B. Phải vận hành thêm broker |
| ThingsBoard làm server | Có sẵn biểu đồ, cảnh báo. Khó làm báo cáo điện năng và giao diện theo ý mình |
| CP2B chỉ chuyển tiếp, không lưu | Mất mạng là mất số liệu. Loại |
| CP2B làm server luôn | Đã bỏ theo yêu cầu. Bản cũ lưu ở nơi soạn thiết kế |

## 3. Nhận diện thiết bị

Địa chỉ đầy đủ: **khu → CP2B → cổng → địa chỉ Modbus**. Mỗi thiết bị có một UUID do server cấp, mọi số liệu gửi lên dùng UUID đó.

| Tên | Khu | CP2B | Cổng | Địa chỉ | Loại |
|---|---|---|---|---|---|
| Máy nén khí | Xưởng A | CP2B-A01 | RS485-1 | 5 | AT-MPM |
| Tủ tổng kho | Kho C | CP2B-C01 | RS485-1 | 5 | Elite 303 |

Số serial đọc từ thiết bị cho biết đồng hồ vật lý nào đang lắp. Serial đổi nghĩa là đồng hồ đã bị thay.

### Profile

Mỗi loại thiết bị là một file JSON trong [profiles/](../profiles/). Thêm hãng mới dùng Modbus RTU thường chỉ cần thêm file, không sửa mã.

| Trường | Ý nghĩa |
|---|---|
| `read` | Các cụm thanh ghi đọc một lần (tối đa 125). `every_seconds: 0` là đọc mỗi vòng |
| `word_order` | `big`: từ cao trước (AT-MPM). `little`: từ thấp trước (Elite) |
| `metrics` | Tên chuẩn, địa chỉ, kiểu số, hệ số nhân, đơn vị |
| `kind` | `gauge`: giá trị tức thời. `counter`: chỉ số cộng dồn |
| `energy_metric` | Chỉ số kWh dùng cho từng mạch |
| `precheck` | Điều kiện phải đúng trước khi cho dùng, ví dụ đơn vị của Elite |
| `identity` | Nơi đọc số serial. Kiểu `hex` luôn đọc từ cao trước, không theo `word_order` |

### Tên chuẩn, giống nhau cho mọi hãng

| Tên | Ý nghĩa | Đơn vị |
|---|---|---|
| `u_l1`, `u_l12`, `u_avg` | Điện áp pha, dây, trung bình | V |
| `i_l1`, `i_n` | Dòng pha, dòng trung tính | A |
| `p_l1`, `p_total` | Công suất tác dụng | W |
| `q_total`, `s_total` | Công suất phản kháng, biểu kiến | var, VA |
| `pf_total`, `freq` | Hệ số công suất, tần số | –, Hz |
| `ea_import`, `ea_import_l1` | Điện năng tiêu thụ, tổng và từng pha | kWh |
| `p_total_max` | Lớn nhất trong phút hoặc giờ | W |

## 4. Phần chạy trên CP2B

Database: [sql/cp2b.sql](../sql/cp2b.sql). Số mới nhất nằm trong RAM (`/run/gsnl/live.json`), không ghi eMMC liên tục.

### Đọc
1. Mỗi cổng có một luồng riêng, đọc lần lượt từng thiết bị. Các cổng chạy song song.
2. Chờ đồng hồ tối đa 300 ms cộng thời gian truyền, thử lại một lần. Sau khi im lặng, nghe thêm 200 ms để câu trả lời trễ không bị nhận nhầm.
3. Hỏng 3 lần liên tiếp thì đánh dấu mất kết nối, mở cảnh báo, và chỉ thử lại mỗi 60 giây để không làm chậm thiết bị khác.
4. Đọc lại được thì đóng cảnh báo.
5. Số không hợp lệ (NaN, vô cực) thì bỏ. **Không bao giờ ghi số giả hoặc lặp số cũ.**

### Gộp và ghi
| Bảng | Lúc ghi | Cách tính |
|---|---|---|
| `sample_1m` | Cuối mỗi phút, gộp mọi thiết bị trong một giao dịch | `gauge`: trung bình. `counter`: số cuối. Thêm `_max` cho chỉ số trong `keep_max` |
| `sample_1h` | Phút đầu của giờ sau | Tính từ `sample_1m`. `pf_total` = `p_total` / `s_total` |
| `energy_hourly` | Cùng lúc với `sample_1h` | Theo quy tắc dưới đây |

Phút không đọc được thì không có dòng, biểu đồ để trống chỗ đó.

### Tính kWh mỗi giờ
Lấy **chỉ số cuối giờ trừ mốc trước đó** (`energy_baseline`), không cộng dồn từ công suất.

| Tình huống | Cách xử lý | `quality` |
|---|---|---|
| Bình thường | Lấy hiệu | 0 |
| Mất dữ liệu nhiều giờ | Cả phần thiếu tính vào giờ đọc lại được. Tổng vẫn đúng | 1 |
| Chỉ số giảm không quá 1 kWh | Coi là 0, giữ mốc cũ | 0 |
| Chỉ số giảm nhiều hơn | Coi là đồng hồ bị xóa về 0, tạo cảnh báo | 2 |
| Serial đổi | Đóng đồng hồ cũ, lấy mốc mới, tạo cảnh báo | – |

### Thời gian
- Lưu giờ UTC, hiển thị và chia ngày theo giờ Việt Nam.
- Đồng bộ bằng NTP. Khi giờ chưa chắc đúng, dòng có `quality = 1`.
- Nếu giờ hệ thống lùi về trước dòng cuối cùng, tạm giữ số liệu trong RAM đến khi giờ đúng.

### Giữ và xóa
- Dữ liệu phút giữ 30 ngày, 64 thiết bị chiếm khoảng 2,9GB. Dữ liệu giờ và kWh giữ 90 ngày.
- Dòng chưa gửi không bị xóa, trừ khi ổ còn dưới 2GB. Khi đó xóa dòng cũ nhất trước, luôn giữ 24 giờ gần nhất.

## 5. Giao tiếp giữa CP2B và server

Mọi lời gọi dùng HTTPS với `Authorization: Bearer <mã CP2B>`. Nội dung nén gzip.

### 5.1 Kết nối CP2B mới
1. Admin tạo CP2B trên web. Server hiện **mã kết nối một lần duy nhất** và chỉ lưu bản băm.
2. Kỹ thuật viên vào CP2B bằng SSH, chạy `gsnl-setup`, nhập địa chỉ server và mã.
3. CP2B tải cấu hình và bắt đầu chạy. Lộ mã thì admin thu hồi riêng CP2B đó.

### 5.2 Nhịp báo và số hiện tại
`POST /api/edge/v1/heartbeat`, mỗi `heartbeat_seconds` của CP2B đó: 10 giây, hoặc 60 giây nếu dùng 4G.

```json
{ "app_version": "1.0.0", "config_version": 7, "clock": 1798455600, "disk_free_mb": 9120,
  "collector_ok": true, "pending_rows": 0, "config_error": null,
  "devices": [ { "uid": "…", "online": true, "ts": 1798455598, "serial_no": "20260512",
                 "values": { "u_l1": 230.2, "p_total": 6850 } } ] }
```
Trả về:
```json
{ "server_time": 1798455601, "config_version": 8,
  "commands": [ { "id": "…", "kind": "test_read", "payload": { "port": "RS485-1", "unit_id": 6, "profile": "at-mpm-i10" } } ] }
```
Đây là số để **xem ngay**, ghi đè vào `device_latest`, không vào lịch sử.

### 5.3 Gửi lịch sử
`POST /api/edge/v1/ingest/{stream}`, với `stream` là `sample_1m`, `sample_1h` hoặc `energy_hourly`.

1. CP2B lấy tối đa 500 dòng có `id` lớn hơn `sync_cursor.last_id`.
2. Server kiểm tra thiết bị có thuộc CP2B đó không, rồi ghi bằng `ON CONFLICT DO NOTHING` trong một giao dịch.
3. Server trả `{ "ack": 48210, "rejected": [ { "id": 48195, "reason": "UNKNOWN_DEVICE" } ] }`.
4. CP2B chỉ dời con trỏ **sau khi nhận được `ack`**. Dòng bị từ chối lưu vào `sync_rejected`.

| Sự cố | Kết quả |
|---|---|
| Mất mạng trước khi gửi | Con trỏ đứng yên, gửi lại sau |
| Server đã lưu nhưng CP2B không nhận được trả lời | Gửi lại, server bỏ qua dòng trùng |
| Một dòng sai | Chỉ dòng đó bị từ chối, không chặn dòng sau |
| Lỗi 5xx hoặc quá giờ | Chờ 5, 10, 20… tối đa 300 giây, cộng ngẫu nhiên để các CP2B không gọi cùng lúc |
| Lỗi 401 | Dừng gửi, ghi log, vẫn thu số liệu. Server sẽ báo CP2B mất liên lạc |

Server từ chối thời điểm quá 5 phút trong tương lai hoặc cũ hơn 40 ngày, để đồng hồ sai giờ không làm bẩn dữ liệu. Nhập lịch sử cũ là thao tác riêng của admin.

### 5.4 Cấu hình
`GET /api/edge/v1/config`, gọi khi `config_version` khác bản đang chạy. Trả về trọn bộ cổng, profile, thiết bị, mạch và ngưỡng.

CP2B kiểm tra rồi áp dụng trong một giao dịch. Nếu lỗi thì **giữ bản cũ** và báo lý do. Thiết bị bị bỏ thì lưu trữ, không xóa.

### 5.5 Cảnh báo và lệnh
- `POST /api/edge/v1/alarms`: gửi từng lần mở và đóng từ `alarm_outbox`, nhận diện bằng UUID nên gửi lại không trùng.
- `POST /api/edge/v1/commands/{id}/result`: trả kết quả đọc thử. Lệnh quá 2 phút thì hết hạn.

## 6. Database trên server

File đầy đủ: [sql/server.sql](../sql/server.sql).

```
site ──< gateway ──< serial_port ──< device >── device_profile
  │         ├──< gateway_command        ├── device_latest
  │         └──< alarm_event            ├──< meter_install
  └──< user_site >── app_user           ├──< sample_1m (chia theo tháng), sample_1h
                                        ├──< alarm_rule
                                        └──< circuit ──< energy_hourly
```

- `sample_1m` chia bảng theo tháng. Xóa dữ liệu cũ là bỏ một bảng con, rất nhanh.
- Khóa chính `(device_id, ts)` là thứ bảo đảm gửi lại không trùng.
- Ngày, tháng trong báo cáo tính theo múi giờ của từng khu (`site.timezone`).
- Mạch tổng của khu chỉ cộng mạch gốc (`parent_id` trống).

**Dung lượng:** thử bằng bản PostgreSQL chạy trong máy tính, mỗi thiết bị chiếm khoảng 3,2MB/ngày.

| Số thiết bị | Dữ liệu phút mỗi ngày | Một năm |
|---|---|---|
| 100 | 0,32 GB | khoảng 117 GB |
| 300 | 1 GB | khoảng 350 GB |

Mặc định giữ dữ liệu phút 1 năm, dữ liệu giờ và kWh lâu dài.

**Mạch điện (`circuit`)**
- `three_phase`: ba kênh là một tải 3 pha, chỉ có mạch `total`.
- `three_single`: ba kênh là ba tải riêng (AT-MPM), có mạch L1, L2, L3.

## 7. Tiến trình nền trên server (`worker`)

| Việc | Chu kỳ |
|---|---|
| CP2B không báo về quá 3 phút (10 phút với 4G) thì mở cảnh báo `gateway_offline` | 30 giây |
| Ổ CP2B còn dưới 2GB thì mở cảnh báo `gateway_disk_low` | 30 giây |
| Tạo bảng tháng, từ 2 tháng trước (để nhận số gửi bù) đến 2 tháng tới | Khi khởi động và mỗi ngày |
| Xóa dữ liệu quá hạn | Mỗi ngày |
| Hủy lệnh quá 2 phút | 30 giây |

Khi một CP2B mất liên lạc, chỉ báo **một** cảnh báo cho CP2B, không báo cho từng thiết bị bên dưới.

## 8. API cho webapp

Mọi đường dẫn bắt đầu bằng `/api`. Trừ đăng nhập, tất cả cần phiên hợp lệ. Lỗi có dạng `{ "error": { "code": "ADDRESS_IN_USE", "message": "Địa chỉ 5 đã dùng trên RS485-1" } }`.

| Phương thức | Đường dẫn | Việc | Quyền |
|---|---|---|---|
| POST | `/login`, `/logout` | Đăng nhập, đăng xuất | – |
| GET | `/me` | Người dùng hiện tại | viewer |
| GET | `/sites`, `/sites/{id}/summary` | Khu và số tổng của khu | viewer |
| POST, PATCH | `/sites` | Quản lý khu | admin |
| GET | `/gateways` | Tình trạng các CP2B | viewer |
| POST | `/gateways` | Tạo CP2B, trả mã kết nối một lần | admin |
| POST | `/gateways/{id}/rotate-token`, `/gateways/{id}/revoke` | Đổi mã, thu hồi | admin |
| GET | `/live?site=` | Số mới nhất và trạng thái thiết bị | viewer |
| GET | `/devices?site=`, `/devices/{id}` | Danh sách, chi tiết | viewer |
| POST, PATCH | `/devices`, `/devices/{id}` | Thêm, sửa | admin |
| POST | `/devices/{id}/archive` | Ngừng dùng, giữ số liệu cũ | admin |
| POST | `/devices/test` | Nhờ CP2B đọc thử, trả mã lệnh | admin |
| GET | `/commands/{id}` | Kết quả đọc thử | admin |
| GET | `/devices/{id}/history?metrics=&from=&to=` | Dữ liệu biểu đồ | viewer |
| GET | `/energy?site=&group=hour\|day\|month&from=&to=` | kWh theo mạch | viewer |
| GET | `/energy/compare?sites=&group=` | So sánh giữa các khu | viewer |
| GET | `/energy/export.csv` | Xuất báo cáo | viewer |
| GET, PATCH | `/circuits` | Tên mạch, mạch cấp trên | xem: viewer, sửa: operator |
| GET | `/alarms?state=open\|all` | Cảnh báo | viewer |
| POST | `/alarms/{id}/ack` | Xác nhận đã biết | operator |
| GET, POST, PATCH, DELETE | `/alarm-rules` | Ngưỡng cảnh báo | operator |
| GET, PATCH | `/ports` | Cổng RS485 của CP2B | admin |
| GET | `/profiles` | Loại thiết bị | viewer |
| GET, POST, PATCH | `/users` | Người dùng và khu được cấp | admin |

`admin` thấy tất cả. `operator` và `viewer` chỉ thấy khu được cấp. Quyền theo khu kiểm tra ở API trong mọi truy vấn, không chỉ ẩn trên giao diện.

`/history` tự chọn nguồn: đến 48 giờ dùng dữ liệu phút, dài hơn dùng dữ liệu giờ.

## 9. Giao diện

**Tổng quan toàn hệ thống**
```
┌───────────────────────────────────────────────────────────────┐
│ Khu [Tất cả ▾]   Tổng quan  Báo cáo  Cảnh báo(2)  CP2B  Cài đặt│
├───────────────────────────────────────────────────────────────┤
│ 186 kW hiện tại    1.420 kWh hôm nay    98/100 thiết bị       │
├───────────────────────────────────────────────────────────────┤
│ Khu        Công suất   Hôm nay     Thiết bị   CP2B            │
│ Xưởng A    82,1 kW     640 kWh     25/25      ● 1/1           │
│ Xưởng B    103,9 kW    780 kWh     38/40      ● 2/2           │
│ Kho C      –           –           –          ○ Mất 14:05     │
└───────────────────────────────────────────────────────────────┘
```

**Tình trạng CP2B**
```
Mã         Khu       Liên lạc        Chờ gửi     Ổ trống   Cấu hình
CP2B-A01   Xưởng A   ● 5 giây trước  0           9,1 GB    Bản 8 ✓
CP2B-C01   Kho C     ○ Mất 14:05     chưa rõ     8,7 GB    Bản 7, chờ bản 8
```

**Chi tiết thiết bị**
```
┌──────────────────────────────────────────────────────────────┐
│ ‹ Máy nén khí   ● Tốt, cập nhật 4 giây trước                 │
│ AT-MPM · RS485-1 / địa chỉ 5 · Serial 20260512               │
├──────────────────────────────────────────────────────────────┤
│          L1        L2        L3        Tổng                  │
│ Áp       230,2 V   231,0 V   229,8 V   –                     │
│ Dòng     10,5 A    11,2 A    9,8 A     –                     │
│ CS       2,31 kW   2,46 kW   2,08 kW   6,85 kW               │
├──────────────────────────────────────────────────────────────┤
│ [Công suất ▾]          [1 giờ] [24 giờ] [7 ngày] [Chọn ngày] │
│  8┤      ╭──╮                                                │
│  4┤ ╭────╯  ╰───      ╭──        khoảng trống = mất dữ liệu  │
│  0┼─────────────────────────                                 │
└──────────────────────────────────────────────────────────────┘
```

**Thêm thiết bị**
```
Cổng [RS485-1 ▾]  Địa chỉ [5]  Loại [Antin AT-MPM (I10) ▾]   [Đọc thử]
✓ Serial 20260512 · 230,2 V · 10,5 A · 6,85 kW
  Hãy so với màn hình đồng hồ hoặc ampe kìm trước khi lưu.
Tên [Máy nén khí]   Đấu dây (•) Một tải 3 pha  ( ) Ba tải riêng   [Lưu]
```

Đọc thử đi qua server rồi tới CP2B, nên phải chờ đến nhịp báo kế tiếp: khoảng 10 giây, hoặc đến 60 giây với 4G. Trong lúc chờ, màn hình hiện "Đang chờ CP2B".

**Quy tắc**
- Thiết bị mất kết nối hiện dấu `–`, không hiện số cũ như số đang chạy.
- Báo cáo đánh dấu những giờ có `quality` khác 0 và giải thích lý do.
- Công suất âm khi mới lắp: nhắc kiểm tra chiều kẹp dòng.
- Dùng được trên điện thoại. Trạng thái dùng cả chữ và ký hiệu, không chỉ màu.
- CP2B mất liên lạc thì hiện "chưa rõ", **không kết luận thiết bị bên dưới bị hỏng**.
- Khi đang gửi bù, báo cáo ghi "đang bổ sung số liệu từ 14:05" để tránh hiểu nhầm là không tiêu thụ.
- Sửa cấu hình xong hiện trạng thái "đang gửi xuống" cho đến khi CP2B báo đã áp dụng.

## 10. Triển khai server trên cloud

**Đã chốt:** server đặt trên cloud, có tên miền, webapp xem được từ mọi nơi. Một tên miền dùng chung cho webapp và cho CP2B gửi số liệu.

**Máy chủ ảo (VPS)** chạy Docker Compose gồm `caddy`, `api`, `worker`, `postgres`. Chọn nơi đặt gần Việt Nam (Việt Nam hoặc Singapore). Dùng máy riêng, không chung với hệ thống Troll.

| Số thiết bị | Dữ liệu phút một năm | Cấu hình đề xuất ban đầu |
|---|---|---|
| 10 | khoảng 12 GB | 2 vCPU, 4GB RAM, SSD 60GB |
| 50 | khoảng 58 GB | 2 vCPU, 4GB RAM, SSD 120GB |
| 100 | khoảng 117 GB | 2 vCPU, 4GB RAM, SSD 250GB |

Dung lượng suy ra từ phép thử. CPU và RAM cần đo lại khi chạy thật.

**Mạng và chứng chỉ**
- Caddy tự xin và gia hạn chứng chỉ HTTPS. Tường lửa chỉ mở 80, 443 và SSH bằng khóa.
- PostgreSQL và `api` chỉ nghe trong mạng nội bộ của Docker.
- CP2B luôn kiểm chứng chỉ của server, không có tùy chọn bỏ qua. Vì vậy CP2B phải có giờ đúng (NTP) rồi mới gửi được.

**Lưu lượng (ước tính, đã nén), 25 thiết bị mỗi CP2B**

| Nhịp số hiện tại | Mỗi tháng |
|---|---|
| 10 giây | khoảng 1,6 GB |
| 60 giây (nên dùng với 4G) | khoảng 0,5 GB |

**Bảo mật webapp trên Internet**
- Mật khẩu tối thiểu 12 ký tự, băm bằng argon2id. Cookie `HttpOnly`, `Secure`, `SameSite=Strict`.
- Sai 5 lần thì chặn 15 phút theo cặp tên và địa chỉ IP, để người ngoài không khóa được tài khoản của người khác.
- Không có trang tự đăng ký. Admin tạo tài khoản.
- Mỗi CP2B một mã riêng, chỉ gửi được số liệu của thiết bị thuộc nó, thu hồi riêng được.
- Nhật ký ghi lại ai đổi cấu hình.

**Sao lưu:** mỗi đêm, mã hóa, gửi sang kho lưu trữ khác nhà cung cấp hoặc khác vùng, giữ 30 bản. Bảng `sample_1m` của tháng đã qua chỉ sao lưu một lần. Thử khôi phục mỗi quý. CP2B giữ 30 ngày nên phần gần đây còn lấy lại được bằng cách đặt lại con trỏ.

**Theo dõi:** `/api/health` cho dịch vụ theo dõi bên ngoài, để biết khi cả server ngừng.

## 11. Phần cứng tại xưởng

| Hạng mục | Ghi chú |
|---|---|
| RS485-1 | Chân 7 (A), 8 (B), `/dev/ttyS2` |
| RS485-2 | Chân 9 (A), 10 (B), `/dev/ttyS1` |
| Số thiết bị | Tối đa 32 mỗi cổng theo hãng. Nên khoảng 25 |
| Thêm cổng | Bộ USB sang RS485 cách ly, đặt tên cố định bằng luật udev |
| Đường dây | Cáp xoắn đôi có chống nhiễu, nối tiếp từng thiết bị, điện trở 120Ω ở hai đầu |
| Nguồn | Nên có bộ lưu điện nhỏ cho CP2B |

**Thời gian một vòng đọc (ước tính)**

| Thiết bị trên một cổng | 9600 baud | 19200 baud |
|---|---|---|
| 25 | khoảng 10 giây | khoảng 6 giây |
| 32 | khoảng 13 giây | khoảng 8 giây |

Vì vậy chu kỳ mặc định là 15 giây. Mọi thiết bị trên một cổng phải cùng baud và parity, nên chia cổng theo hãng.

## 12. Quy trình lắp

**CP2B mới**
1. Đổi mật khẩu `admin` và `root`, SSH dùng khóa, tắt đăng nhập root, tường lửa chỉ mở 22 trong mạng nội bộ.
2. Tạo CP2B trên web, chép mã kết nối.
3. Chạy `gsnl-setup` trên CP2B. Trang "CP2B" trên web phải hiện đã liên lạc.

**Đồng hồ mới**
1. Nối riêng thiết bị, đặt địa chỉ. AT-MPM mặc định đều là 1.
2. Đặt đúng dòng sơ cấp CT. AT-MPM mặc định là 5, sai thì dòng và kWh đều sai.
3. Với Elite, đặt **Unit = None** trong menu MODBUS.
4. Dán nhãn, ví dụ `A01 / RS485-1 / 05`, rồi mắc vào đường chung.
5. Thêm trên web, bấm **Đọc thử**, so với đồng hồ, rồi lưu.

## 13. Cấu trúc mã nguồn

```
gsnl/
  edge/       collector/  sync/  cli/  shared/ (giải mã, profile, database)
  server/     api/  worker/  migrations/
  web/        src/pages/  src/components/  src/api/
  profiles/   dùng chung cho CP2B và server
  simulator/  đồng hồ giả lập, mạng chập chờn
  deploy/     cp2b/ (systemd)   server/ (docker compose)
```

## 14. Các giai đoạn

| Giai đoạn | Xong khi |
|---|---|
| **1. Đọc thật** | `gsnl-read` đọc 1 AT-MPM và 1 Elite đúng với màn hình đồng hồ |
| **2. Thu và lưu trên CP2B** | Chạy liên tục, rút điện giữa chừng không hỏng database |
| **3. Server nhận số liệu** | Ngắt mạng 24 giờ, nối lại, số dòng hai bên bằng nhau và không trùng |
| **4. Cấu hình từ server** | Thêm thiết bị ở server, CP2B tự áp dụng. Cấu hình sai thì giữ bản cũ |
| **5. Webapp** | Đủ màn hình. Người dùng khu A không đọc được số liệu khu B qua API |
| **6. Nghiệm thu** | Chạy 7 ngày đủ số thiết bị. kWh khớp chỉ số trên đồng hồ |

## 15. Đã kiểm tra và chưa kiểm tra

**Đã chạy thử trên máy tính, dữ liệu giả lập**
- Địa chỉ thanh ghi trong profile AT-MPM và Elite khớp tài liệu hãng, giải mã đúng cả hai thứ tự từ.
- Quy tắc tính kWh đúng khi mất dữ liệu, khi đồng hồ bị xóa số và khi chỉ số dao động nhẹ.
- Hai CP2B gửi số liệu về PostgreSQL: đủ, không trùng, dù nhiều lần xác nhận bị làm mất.
- Hai CP2B cùng cổng, cùng địa chỉ 5 mà số liệu không lẫn. CP2B gửi số liệu của thiết bị không thuộc mình thì bị từ chối.
- Báo cáo chia ngày đúng giờ Việt Nam qua giao thừa.

**Phải kiểm tra trên thiết bị và mạng thật**
- Mức dùng RAM và CPU trên CP2B, tải của server.
- Tốc độ baud của AT-MPM: tài liệu không ghi.
- Mã hàm đọc của Elite: đang dùng 03 theo suy luận. Địa chỉ có thể lệch 1.
- Elite có cho đọc liền cụm chứa thanh ghi "Reserved" không. Nếu không thì tách cụm.
- Số serial AT-MPM ở `0x6600`, vì bảng và ví dụ trong tài liệu mâu thuẫn.
- CP2B có giữ được giờ khi mất điện và mất mạng không.
- Tải cấu hình, lệnh và phân quyền mới ở mức thiết kế.
