# Kế hoạch 2: Webapp trên cloud. Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Người dùng đăng nhập từ bất kỳ đâu để xem số liệu, báo cáo, cảnh báo và quản lý thiết bị.

**Architecture:** Thêm API cho webapp vào cùng ứng dụng FastAPI của [kế hoạch 1](ke-hoach-1-cp2b-len-cloud.md). Webapp là file tĩnh do Caddy phục vụ trên cùng tên miền, nên không cần CORS.

**Tech Stack:** FastAPI, psycopg 3, argon2-cffi; React, Vite, TypeScript, TanStack Query, ECharts, Vitest, Playwright.

**Spec:** [thiet-ke.md](thiet-ke.md), chủ yếu mục 6, 8, 9, 10.

## Global Constraints

- Làm sau Task 14 của kế hoạch 1.
- Mọi truy vấn số liệu đi qua hàm lọc theo khu. Không dựa vào việc ẩn trên giao diện.
- Không có trang tự đăng ký.
- Mọi lỗi có dạng `{"error": {"code": str, "message": str}}`, `message` bằng tiếng Việt.
- Thay đổi cấu hình thiết bị phải tăng `gateway.config_version` và ghi `audit_log` trong cùng giao dịch.
- Dùng được ở bề rộng 375px. Trạng thái có cả chữ và ký hiệu, không chỉ màu.
- Thiết bị mất kết nối hiện `–`, không hiện số cũ như số đang chạy.

## Review Focus

1. Người dùng khu A đoán UUID thiết bị khu B: phải nhận 404, giống như không tồn tại. (Task 1, 3)
2. CP2B mất liên lạc: hiện "chưa rõ", không báo mọi thiết bị bên dưới hỏng. (Task 2, 5)
3. Đang gửi bù sau khi mất mạng: báo cáo phải nói còn thiếu, không hiện 0 kWh. (Task 3, 6)
4. Đặt mạch A dưới B rồi B dưới A: phải bị từ chối, nếu không tổng sẽ sai. (Task 2)
5. Người lạ thử mật khẩu liên tục với tên admin: bị chặn, nhưng admin thật ở IP khác vẫn vào được. (Task 1)

## File Structure

```
server/gsnl_server/web_api/  auth.py scope.py devices.py gateways.py readings.py alarms.py
server/tests/web/
web/src/  api/client.ts  format.ts  pages/  components/
web/e2e/
```

### Task 1: Đăng nhập và phân quyền theo khu

**Files:**
- Create: `server/gsnl_server/web_api/{auth,scope}.py`
- Test: `server/tests/web/{conftest,test_auth,test_scope}.py`

**Interfaces:**
- Consumes: `create_app`, fixture `gateway_a`, `gateway_b` (kế hoạch 1, Task 9)
- Produces: `require(role: Literal["viewer", "operator", "admin"])`; `visible_sites(conn, user) -> list[str] | None` (`None` là tất cả); `/api/login`, `/api/logout`, `/api/me`, `/api/users`; lệnh `gsnl-server create-admin <tên>` hỏi mật khẩu trên màn hình; fixture `admin`, `operator_a`, `viewer_a`, `anonymous`

- [ ] **Step 1: Viết test:**
  - cookie có `HttpOnly; Secure; SameSite=Strict`; đăng xuất hoặc quá 7 ngày thì phiên hết hiệu lực
  - sai tên và sai mật khẩu trả cùng lỗi 401 và mất thời gian tương đương (vẫn băm khi tên không tồn tại)
  - sai 5 lần từ một IP thì IP đó bị 429 trong 15 phút với tên đó; IP khác vẫn đăng nhập được. Địa chỉ IP lấy từ Caddy, không tin `X-Forwarded-For` do người gọi tự đặt
  - mật khẩu dưới 12 ký tự bị từ chối; khóa người dùng làm mất phiên ngay; không khóa hoặc hạ quyền được admin cuối cùng
  - `test_every_web_route_requires_login`: duyệt `app.routes`, mọi đường dẫn trừ `/api/login`, `/api/health` và `/api/edge/` phải trả 401 khi không có cookie
  - `POST` có `Origin` khác tên miền của mình bị 403
- [ ] **Step 2: Chạy, phải hỏng. Viết mã. Chạy lại, phải đạt. Commit** `feat: add login and site permissions`

### Task 2: Khu, CP2B, thiết bị, mạch

**Files:**
- Create: `server/gsnl_server/web_api/{gateways,devices}.py`
- Test: `server/tests/web/{test_gateways,test_devices}.py`

**Interfaces:**
- Consumes: `require`, `visible_sites`, `create_command`
- Produces: `/api/sites`, `/api/gateways`, `/api/live`, `/api/devices`, `/api/devices/test`, `/api/commands/{id}`, `/api/circuits`, `/api/ports`, `/api/profiles`. Trạng thái thiết bị trong `/api/live` là `online`, `offline` hoặc `unknown` (CP2B mất liên lạc hoặc collector ngừng), chỉ `online` mới có `values`

- [ ] **Step 1: Viết test:**
  - tạo CP2B trả mã kết nối đúng một lần; đổi mã thì mã cũ bị từ chối ngay
  - trùng địa chỉ trả 409 `ADDRESS_IN_USE`, "Địa chỉ 5 đã dùng trên RS485-1"; cùng địa chỉ trên CP2B khác thì được
  - sửa thiết bị tăng `config_version` của đúng CP2B đó; thiết bị báo `config_state` là `pending` cho đến khi `applied_config` theo kịp
  - ngừng dùng thiết bị thì địa chỉ dùng lại được và lịch sử vẫn xem được
  - CP2B im 4 phút → mọi thiết bị của nó là `unknown`, không phải `offline`
  - mạch A dưới B rồi B dưới A trả 422 `CIRCUIT_LOOP`, vòng qua ba mạch cũng vậy; mạch cấp trên phải cùng khu
  - `operator` sửa được tên mạch, không thêm được thiết bị
- [ ] **Step 2: Chạy, phải hỏng. Viết mã. Chạy lại, phải đạt. Commit** `feat: add site, gateway and device API`

### Task 3: Lịch sử, báo cáo kWh, cảnh báo

**Files:**
- Create: `server/gsnl_server/web_api/{readings,alarms}.py`
- Test: `server/tests/web/{test_readings,test_alarms}.py`

**Interfaces:**
- Produces:
  - `/api/devices/{id}/history` → `{"resolution": "1m" | "1h", "ts": [int], "series": {metric: [float | null]}}`
  - `/api/energy` → `{"rows": [{"circuit_id", "name", "site_id", "period", "kwh", "quality"}], "total_kwh", "complete_until": {gateway_id: int}}`
  - `/api/energy/compare`, `/api/energy/export.csv`, `/api/alarms`, `/api/alarms/{id}/ack`, `/api/alarm-rules`

- [ ] **Step 1: Viết test:**
  - đến 48 giờ dùng `1m`, dài hơn dùng `1h`; quá 2 năm trả 422 `RANGE_TOO_LONG`; quá 8 chỉ số trả 422
  - phút thiếu trả `null`, để biểu đồ đứt đoạn
  - kWh lúc 23:30 ngày 31/12 giờ Việt Nam thuộc ngày 31/12, lúc 00:30 thuộc 01/01
  - `total_kwh` không cộng mạch có mạch cấp trên trong cùng báo cáo
  - `complete_until` là giờ `energy_hourly` mới nhất của từng CP2B, để web biết còn đang gửi bù
  - `viewer_a` xin thiết bị khu B nhận 404; `sites=` có khu B thì khu B bị bỏ khỏi kết quả; CSV cũng vậy
  - CSV có BOM UTF-8; tên mạch bắt đầu bằng `=`, `+`, `-`, `@` được thêm `'` phía trước
  - sửa ngưỡng tăng `config_version`; `viewer` không xác nhận được cảnh báo
- [ ] **Step 2: Chạy, phải hỏng. Viết mã. Chạy lại, phải đạt. Commit** `feat: add history, energy and alarm API`
- [ ] **Step 3: Đo với 100 thiết bị, 60 ngày dữ liệu phút trên máy cloud.** Lịch sử 48 giờ và báo cáo tháng đều dưới 1 giây. Ghi số đo vào `docs/server.md`.

### Task 4: Khung web và đăng nhập

**Files:**
- Create: `web/` (Vite), `web/src/api/client.ts`, `web/src/format.ts`, `web/src/pages/Login.tsx`
- Modify: `deploy/server/Caddyfile`, `deploy/server/docker-compose.yml`
- Test: `web/src/format.test.ts`

**Interfaces:**
- Produces: `formatPower(w: number | null): string`, `formatEnergy(kwh: number | null): string`, `formatTime(ts: number): string`; `api.get<T>(path)`, `api.post<T>(path, body)`, gặp 401 thì về `/dang-nhap`

- [ ] **Step 1: Viết test**

```ts
// web/src/format.test.ts
import { expect, test } from 'vitest'
import { formatEnergy, formatPower } from './format'

test('formats power in kW with a Vietnamese decimal comma', () => {
  expect(formatPower(6850)).toBe('6,85 kW')
  expect(formatPower(420)).toBe('420 W')
  expect(formatPower(-6850)).toBe('-6,85 kW')
  expect(formatPower(null)).toBe('–')
})

test('formats energy', () => {
  expect(formatEnergy(1420)).toBe('1.420 kWh')
  expect(formatEnergy(null)).toBe('–')
})
```

- [ ] **Step 2: Chạy, phải hỏng.** `npm test` **Viết mã. Chạy lại, phải đạt.**
- [ ] **Step 3: Caddy phục vụ file web,** mọi đường dẫn không phải `/api` và không phải file thì trả `index.html`. Thêm HSTS và `Content-Security-Policy: default-src 'self'; style-src 'self' 'unsafe-inline'`. Đưa lên cloud, đăng nhập được từ điện thoại dùng mạng 4G.
- [ ] **Step 4: Commit** `feat: add web shell and login`

### Task 5: Tổng quan và tình trạng CP2B

**Files:**
- Create: `web/src/pages/{Overview,Gateways}.tsx`
- Test: `web/src/pages/{Overview,Gateways}.test.tsx`

- [ ] **Step 1: Viết test:** `offline` hiện "Mất từ 14:05" và `–`; `unknown` hiện "Chưa rõ" kèm "CP2B-C01 mất liên lạc"; khu có CP2B mất liên lạc hiện `–` thay cho công suất; lỗi mạng giữ trang và hiện "Không kết nối được server"; CP2B hiện số dòng chờ gửi, ổ trống, bản cấu hình.
- [ ] **Step 2: Chạy, phải hỏng. Viết mã,** làm mới mỗi 10 giây, dừng khi tab bị ẩn. **Chạy lại, phải đạt. Commit** `feat: add overview and gateway pages`

### Task 6: Chi tiết thiết bị và báo cáo

**Files:**
- Create: `web/src/pages/{Device,Report}.tsx`, `web/src/components/HistoryChart.tsx`
- Test: `web/src/pages/{Device,Report}.test.tsx`

- [ ] **Step 1: Viết test:** biểu đồ đặt `connectNulls: false`; `quality` 1 hiện "Gồm cả phần thiếu số liệu trước đó", `quality` 2 hiện "Đồng hồ bị xóa số"; `complete_until` cũ hơn 2 giờ hiện "Đang bổ sung số liệu từ …"; công suất âm hiện "Kiểm tra chiều kẹp dòng"; Elite không hiện mạch L1–L3; nút xuất CSV dùng đúng khu và khoảng ngày đang chọn.
- [ ] **Step 2: Chạy, phải hỏng. Viết mã. Chạy lại, phải đạt. Commit** `feat: add device detail and energy report`

### Task 7: Cảnh báo, cài đặt, nghiệm thu

**Files:**
- Create: `web/src/pages/{Alarms,Settings*}.tsx`
- Test: `web/e2e/{settings,permissions}.spec.ts`

- [ ] **Step 1: Viết test Playwright** với server thật và CP2B giả lập:
  - tạo CP2B, chép mã, CP2B giả lập kết nối, trang CP2B hiện đã liên lạc
  - thêm thiết bị: nút **Lưu** chỉ bật sau khi **Đọc thử** thành công; đổi cổng, địa chỉ hoặc loại thì phải đọc thử lại; trong lúc chờ hiện "Đang chờ CP2B"; quá 2 phút hiện "CP2B không trả lời"
  - lưu xong hiện "Đang gửi xuống CP2B", rồi thiết bị có số trên trang tổng quan
  - người dùng khu A không thấy khu B ở bất kỳ trang nào; `viewer` không thấy mục Cài đặt
  - mọi trang dùng được ở bề rộng 375px, không cuộn ngang
- [ ] **Step 2: Chạy, phải hỏng. Viết mã. Chạy lại, phải đạt. Commit** `feat: add alarms and settings pages`
- [ ] **Step 3: Nghiệm thu trên cloud với CP2B thật:** thêm một đồng hồ hoàn toàn bằng web; xem từ điện thoại ngoài công ty; so báo cáo kWh một ngày với chỉ số đồng hồ; rút mạng CP2B 1 giờ và xem web hiển thị đúng lúc mất và lúc gửi bù.

## Không nằm trong hai kế hoạch

Điều khiển thiết bị, tính tiền điện, gửi cảnh báo qua email hoặc Telegram, đăng nhập hai lớp. Hai mục cuối nên làm sớm khi hệ thống chạy ổn.
