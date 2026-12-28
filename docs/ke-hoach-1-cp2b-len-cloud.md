# Kế hoạch 1: Số liệu từ CP2B lên cloud. Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Một CP2B thật đọc đồng hồ điện và gửi số liệu lên server cloud, không mất và không trùng khi đứt mạng.

**Architecture:** Trên CP2B, `gsnl-collector` đọc RS485 và ghi SQLite; `gsnl-sync` đẩy số liệu qua HTTPS và nhận cấu hình, lệnh. Trên cloud, `api` ghi vào PostgreSQL, `worker` làm việc định kỳ, Caddy lo HTTPS. Webapp nằm ở [kế hoạch 2](ke-hoach-2-webapp.md).

**Tech Stack:** Python 3.12, minimalmodbus 2.1.1, httpx, SQLite (WAL); FastAPI, psycopg 3, PostgreSQL 16, Docker Compose, Caddy; pytest.

**Spec:** [thiet-ke.md](thiet-ke.md), kèm [sql/cp2b.sql](../sql/cp2b.sql), [sql/server.sql](../sql/server.sql), [profiles/](../profiles/).

## Các chặng

| Chặng | Task | Dừng lại được với kết quả gì |
|---|---|---|
| 1. Đọc thật | 1–3 | `gsnl-read` đọc đúng 1 AT-MPM và 1 Elite |
| 2. CP2B thu và lưu | 4–8 | CP2B tự ghi số liệu ngày đêm |
| 3. Server nhận | 9–13 | CP2B và server nói chuyện được trên máy lập trình |
| 4. Lên cloud | 14–15 | Số liệu thật chạy về tên miền của mình |

**Task 3 là cổng kiểm tra.** Số đọc được phải khớp màn hình đồng hồ rồi mới cài lên CP2B thật ở Task 15. Task 4–14 không cần thiết bị, làm trước được, nhưng profile có thể phải sửa theo kết quả Task 3.

## Global Constraints

- Mã nằm trong repo riêng `gsnl/`, không nằm trong repo Troll. Chép `sql/`, `profiles/` và `thiet-ke.md` sang.
- Phần `edge/` phải chạy trên Ubuntu 24.04 **32-bit armhf**, RAM 512MB. Không thêm thư viện cần biên dịch nếu có cách khác.
- Chỉ đọc thiết bị: **chỉ dùng mã hàm 03 và 04**. Không có đường nào trong mã gửi 06 hoặc 10.
- Chỉ `gsnl-collector` mở cổng RS485. Chỉ `gsnl-sync` gọi ra mạng.
- Không bao giờ ghi số giả, số lặp lại, NaN hoặc vô cực.
- Số liệu lưu theo giây UTC. Chia ngày, tháng theo `site.timezone`, mặc định `Asia/Ho_Chi_Minh`.
- Mỗi kết nối SQLite: `foreign_keys=ON`, `busy_timeout=5000`, `synchronous=NORMAL`.
- Chờ đồng hồ tối đa 300 ms **cộng thời gian truyền** (câu trả lời dài ở 4800 baud đã mất hơn 300 ms), thử lại 1 lần. Sau khi im lặng, nghe thêm 200 ms để bỏ câu trả lời trễ. 3 vòng hỏng liên tiếp là mất kết nối, sau đó thử lại mỗi 60 giây.
- Dòng `sample_1m`, `sample_1h`, `energy_hourly` đã ghi thì không sửa. Con trỏ chỉ dời sau khi server trả `ack`.
- CP2B luôn kiểm chứng chỉ HTTPS. Không có tùy chọn tắt.
- Mã kết nối và mật khẩu không nằm trong git, log hoặc database dạng gốc.
- Thông báo cho người dùng bằng tiếng Việt. Mã và tên biến bằng tiếng Anh.

## Review Focus

1. Một cụm thanh ghi đọc được, cụm kia hỏng: cả lần đọc phải bị bỏ. (Task 2)
2. Ổ CP2B đầy hoặc SQLite lỗi: vẫn đọc và vẫn gửi số hiện tại, không thoát. (Task 7)
3. CP2B ngắt mạng qua đầu tháng: số gửi bù phải vào được bảng của tháng trước. (Task 10)
4. Cấu hình mới bị lỗi: CP2B giữ bản cũ và tiếp tục đọc, không dừng. (Task 12)
5. Gói nén nhỏ bung ra rất lớn gửi vào API công khai: phải bị từ chối, không làm hết RAM. (Task 10)

## File Structure

```
gsnl/
  profiles/*.json
  edge/pyproject.toml          lệnh: gsnl-read, gsnl-collector, gsnl-sync, gsnl-setup, gsnl-status
  edge/gsnl/
    profile.py bus.py reader.py cli.py
    schema.sql db.py live.py rollup.py energy.py alarms.py collector.py retention.py
    push.py       đẩy lịch sử theo con trỏ
    server_api.py gọi HTTPS tới server
    config.py     áp dụng cấu hình từ server
    sync.py       vòng chạy của gsnl-sync
  edge/simulator/meter.py
  edge/tests/
  server/pyproject.toml        lệnh: gsnl-server migrate | provision | worker
  server/gsnl_server/
    app.py db.py settings.py provision.py
    edge_api.py   mọi đường dẫn /api/edge/v1
    worker.py
  server/migrations/0001_init.sql   bản chép của sql/server.sql
  server/tests/
  deploy/cp2b/    systemd, install.sh
  deploy/server/  docker-compose.yml, Caddyfile, backup.sh
```

---

## Chặng 1: Đọc thật

### Task 1: Đọc profile và giải mã thanh ghi

**Files:**
- Create: `edge/pyproject.toml`, `edge/gsnl/__init__.py`, `edge/gsnl/profile.py`, `profiles/*.json`
- Test: `edge/tests/test_profile.py`

**Interfaces:**
- Produces:
  - `Metric(key: str, addr: int, type: str, scale: float, unit: str, kind: str)`
  - `ReadBlock(fc: int, addr: int, count: int, every_seconds: int)`
  - `Profile(code, version, name, word_order, channels, energy_metric, keep_max, identity, precheck, reads: list[ReadBlock], metrics: list[Metric])`
  - `load_profile(source: Path | dict) -> Profile`, lỗi thì ném `ProfileError(ValueError)`
  - `decode_words(words: list[int], type: str, word_order: str) -> float | int | str` với `type` là `f32`, `f64`, `u32`, `hex`
  - `decode_block(profile: Profile, block: ReadBlock, words: list[int]) -> dict[str, float]`

- [ ] **Step 1: Viết test**

```python
# edge/tests/test_profile.py
import copy, json, struct
from pathlib import Path
import pytest
from gsnl.profile import ProfileError, decode_block, decode_words, load_profile

PROFILES = Path(__file__).parents[2] / "profiles"

def test_f32_big_from_at_mpm_manual():
    assert decode_words([0x4366, 0x3334], "f32", "big") == pytest.approx(230.2, abs=1e-4)

def test_f32_little_for_elite():
    assert decode_words([0x3333, 0x4366], "f32", "little") == pytest.approx(230.2, abs=1e-4)

def test_f64_little():
    words = list(struct.unpack(">4H", struct.pack(">d", 1250650.0)))[::-1]
    assert decode_words(words, "f64", "little") == 1250650.0

def test_hex_ignores_word_order():
    assert decode_words([0x2026, 0x0512], "hex", "little") == "20260512"

@pytest.mark.parametrize("path", sorted(PROFILES.glob("*.json")), ids=lambda p: p.stem)
def test_shipped_profiles_load(path):
    profile = load_profile(path)
    assert all(b.fc in (3, 4) and b.count <= 125 for b in profile.reads)

def test_scale_is_applied_and_nan_is_dropped():
    profile = load_profile(PROFILES / "elite-modbus.json")
    block = next(b for b in profile.reads if b.addr == 0x0258)
    words = [0] * block.count
    words[0:4] = list(struct.unpack(">4H", struct.pack(">d", 1250650.0)))[::-1]
    words[4:8] = list(struct.unpack(">4H", struct.pack(">d", float("nan"))))[::-1]
    values = decode_block(profile, block, words)
    assert values["ea_import"] == pytest.approx(1250.65)
    assert "ea_export" not in values

@pytest.mark.parametrize("change", [
    lambda p: p["metrics"][0].update(addr="0x9999"),
    lambda p: p["metrics"][1].update(key=p["metrics"][0]["key"]),
    lambda p: p["read"][0].update(fc=6),
    lambda p: p["read"][0].update(count=126),
    lambda p: p["energy_metric"].update(total="khong_co"),
])
def test_bad_profile_is_rejected(change):
    raw = copy.deepcopy(json.loads((PROFILES / "at-mpm-i10.json").read_text()))
    change(raw)
    with pytest.raises(ProfileError):
        load_profile(raw)
```

- [ ] **Step 2: Chạy, phải hỏng.** `cd edge && pytest tests/test_profile.py -v` → `ModuleNotFoundError: gsnl`
- [ ] **Step 3: Viết `pyproject.toml`** với `requires-python = ">=3.12"` và `[tool.pytest.ini_options] pythonpath = ["."]`, **rồi viết `profile.py`** theo chữ ký ở trên. `hex` luôn đọc từ cao trước. Mỗi chỉ số phải nằm trọn trong đúng một cụm đọc.
- [ ] **Step 4: Chạy lại, phải đạt.** `pytest tests/test_profile.py -v` → 13 passed
- [ ] **Step 5: Commit** `feat: load device profiles and decode registers`

### Task 2: Đọc trọn một thiết bị, có đồng hồ giả lập

**Files:**
- Create: `edge/gsnl/bus.py`, `edge/gsnl/reader.py`, `edge/simulator/__init__.py`, `edge/simulator/meter.py`
- Test: `edge/tests/test_reader.py`

**Interfaces:**
- Consumes: `Profile`, `load_profile`, `decode_words`, `decode_block`
- Produces:
  - `BusError(Exception)` (đồng hồ trả lời sai), `NoAnswerError`, `RefusedError`, `GarbledError` (im lặng, từ chối, nhiễu), `PortError(Exception)` (mất cổng, collector phải mở lại cổng); `SerialBus(path, baudrate=9600, parity="N", stopbits=1, timeout=0.3, retries=1, settle=0.2)`, giữ cổng độc quyền, có `.read(unit_id, fc, addr, count) -> list[int]` và `.close()`
  - `PrecheckError(Exception)`, thông báo lấy từ `precheck[].message`
  - `read_device(bus, unit_id: int, profile: Profile, include_slow: bool = True) -> dict[str, float]`. `include_slow=False` bỏ các cụm có `every_seconds > 0`
  - `identify(bus, unit_id, profile) -> str`, `run_precheck(bus, unit_id, profile) -> None`
  - `simulator.meter.Meter(profile, unit_id, values: dict[str, float], serial: int)` có `.mute: bool`, `.broken_addrs: set[int]`, `.set_word(fc, addr, word)`
  - `simulator.meter.SerialLine(meters)` dùng với `with`, có `.path`

- [ ] **Step 1: Viết test**

```python
# edge/tests/test_reader.py
from pathlib import Path
import pytest
from gsnl.bus import BusError, SerialBus
from gsnl.profile import load_profile
from gsnl.reader import PrecheckError, identify, read_device, run_precheck
from simulator.meter import Meter, SerialLine

PROFILES = Path(__file__).parents[2] / "profiles"
AT = load_profile(PROFILES / "at-mpm-i10.json")
ELITE = load_profile(PROFILES / "elite-modbus.json")
VALUES = {"u_l1": 230.2, "i_l1": 10.5, "p_total": 6850.0, "ea_import": 1250.65}

@pytest.fixture
def line():
    meters = [Meter(AT, 1, VALUES, serial=0x20260512), Meter(ELITE, 2, VALUES, serial=0x99)]
    with SerialLine(meters) as serial_line:
        bus = SerialBus(serial_line.path, timeout=0.1)
        yield bus, meters
        bus.close()

@pytest.mark.parametrize("unit_id,profile", [(1, AT), (2, ELITE)])
def test_two_brands_give_the_same_names_and_units(line, unit_id, profile):
    values = read_device(line[0], unit_id, profile)
    assert {k: round(values[k], 2) for k in VALUES} == VALUES

def test_silent_meter_raises(line):
    line[1][0].mute = True
    with pytest.raises(BusError):
        read_device(line[0], 1, AT)
    assert read_device(line[0], 2, ELITE)["u_l1"] == pytest.approx(230.2, abs=0.01)

def test_one_broken_block_discards_the_whole_reading(line):
    line[1][0].broken_addrs.add(0x0600)
    with pytest.raises(BusError):
        read_device(line[0], 1, AT)

def test_identify_reads_the_serial_number(line):
    assert identify(line[0], 1, AT) == str(0x20260512)
    assert identify(line[0], 2, ELITE) == "0000000000000099"

def test_elite_with_wrong_energy_unit_is_refused(line):
    run_precheck(line[0], 2, ELITE)
    line[1][1].set_word(3, 0x0053, 0x3F80)  # 1.0 = kilo
    with pytest.raises(PrecheckError, match="None"):
        run_precheck(line[0], 2, ELITE)
```

- [ ] **Step 2: Chạy, phải hỏng.** `pytest tests/test_reader.py -v` → `ModuleNotFoundError: gsnl.bus`
- [ ] **Step 3: Viết `simulator/meter.py`.** Dùng `pty.openpty()` và một luồng nền: kiểm CRC, trả lời mã hàm 03/04. Địa chỉ không có thì trả lỗi 02, thanh ghi trống nằm trong cụm đọc thì trả 0.
- [ ] **Step 4: Viết `bus.py` và `reader.py`.** `SerialBus` bọc `minimalmodbus.Instrument`, đổi mọi `OSError` và `ValueError` thành `BusError`. Từ chối `fc` khác 3, 4.
- [ ] **Step 5: Chạy lại, phải đạt.** `pytest -v` → 19 passed
- [ ] **Step 6: Commit** `feat: read a whole meter over Modbus RTU`

### Task 3: Công cụ `gsnl-read` và kiểm tra trên thiết bị thật

**Files:**
- Create: `edge/gsnl/cli.py`, `docs/kiem-tra-thiet-bi.md`
- Test: `edge/tests/test_cli.py`

**Interfaces:**
- Produces: `main(argv: list[str] | None = None) -> int`. Tham số: `--port`, `--baud`, `--parity`, `--unit`, `--profile`, `--scan` (dò địa chỉ 1–247), `--raw FC ADDR COUNT` (in từng từ dạng hex), `--watch SECONDS`. Mã thoát: 0 đọc được, 2 không trả lời, 3 sai điều kiện (precheck)

- [ ] **Step 1: Viết test** dùng `SerialLine`: đọc AT-MPM in ra `u_l1`, `230.20` và `V`, thoát 0; đồng hồ `mute` thì thoát 2 và in "Không trả lời"; Elite sai đơn vị thì thoát 3; `--raw 4 0 2` in `4366 3333`.
- [ ] **Step 2: Chạy, phải hỏng.** `pytest tests/test_cli.py -v`
- [ ] **Step 3: Viết `cli.py`.** `--scan` thử thanh ghi `identity` của profile, chờ 300 ms mỗi địa chỉ, chỉ hỏi lại khi tín hiệu lỗi.
- [ ] **Step 4: Chạy lại, phải đạt. Commit** `feat: add gsnl-read command`
- [ ] **Step 5: Kiểm tra trên CP2B thật, cần người có mặt tại thiết bị.** Ghi kết quả vào `docs/kiem-tra-thiet-bi.md`:

| Việc | Cách làm | Nếu không đạt |
|---|---|---|
| Thư viện cài được trên armhf | `pip install minimalmodbus httpx` | Dùng gói `apt`, ghi lại phiên bản |
| Tốc độ baud AT-MPM | Thử 9600, 19200, 4800, 38400 với `--unit 1` | Hỏi hãng |
| Model I10 hay I20 | Xem nhãn, thử `--raw 4 0x4E 2` | Dùng profile I10 |
| Serial AT-MPM ở `0x6600` | `--raw 3 0x6600 2`, so với nhãn | Bỏ `identity` khỏi profile, thêm cách nhập tay |
| Elite dùng mã hàm 03, không lệch địa chỉ | `--raw 3 0x64 2`, so với màn hình | Thử `0x63` và mã 04, sửa profile |
| Elite đọc liền qua vùng Reserved | Đọc trọn cụm `0x64`, 90 thanh ghi | Tách cụm trong profile |
| Số đúng | Áp, dòng, công suất, kWh so với màn hình hoặc ampe kìm | Dừng, tìm nguyên nhân |
| Thời gian một thiết bị | `--watch 5` trong 10 phút, ghi thời gian và số lần lỗi | Tính lại chu kỳ mặc định |

- [ ] **Step 6: Sửa profile theo kết quả, chạy lại toàn bộ test, commit** `fix: correct profiles against real meters`

---

## Chặng 2: CP2B thu và lưu

### Task 4: Database và số trực tiếp trên CP2B

**Files:**
- Create: `edge/gsnl/schema.sql`, `edge/gsnl/db.py`, `edge/gsnl/live.py`
- Test: `edge/tests/test_db.py`

**Interfaces:**
- Produces:
  - `connect(path: Path) -> sqlite3.Connection`, `row_factory = sqlite3.Row`, đã đặt các PRAGMA
  - `init_db(path: Path) -> None`: tạo bảng từ `schema.sql` nếu chưa có, chạy lại không hỏng
  - `write_live(path, snapshot: dict) -> None`: ghi file tạm rồi đổi tên; `read_live(path) -> dict | None`

- [ ] **Step 1: Viết test:** `init_db` hai lần không lỗi và không mất dữ liệu; trùng địa chỉ trên một cổng ném `IntegrityError`, nhưng thiết bị đã lưu trữ thì không; `foreign_keys` đang bật; file live hỏng hoặc thiếu thì `read_live` trả `None`.
- [ ] **Step 2: Chạy, phải hỏng.** `pytest tests/test_db.py -v`
- [ ] **Step 3: Viết mã.** `schema.sql` chép nguyên `sql/cp2b.sql`. **Chạy lại, phải đạt. Commit** `feat: add gateway database`

### Task 5: Gộp phút, giờ và tính kWh

**Files:**
- Create: `edge/gsnl/rollup.py`, `edge/gsnl/energy.py`
- Test: `edge/tests/test_rollup.py`, `edge/tests/test_energy.py`

**Interfaces:**
- Produces:
  - `MinuteBuffer().add(device_id: int, ts: int, values: dict)`; `.flush(now: int, profiles: dict[int, Profile]) -> list[tuple[int, int, dict]]` trả `(device_id, phút, data)` của các phút **đã kết thúc**
  - `hourly(profile: Profile, rows: list[dict]) -> dict`
  - `Baseline(ts: int, value: float)`; `HourResult(kwh: float, quality: int, baseline: Baseline)`; `close_hour(baseline: Baseline, hour_end: int, value: float) -> HourResult`

- [ ] **Step 1: Viết test**

```python
# edge/tests/test_rollup.py
from pathlib import Path
from gsnl.profile import load_profile
from gsnl.rollup import MinuteBuffer, hourly

AT = load_profile(Path(__file__).parents[2] / "profiles" / "at-mpm-i10.json")

def test_minute_uses_average_max_and_last_counter():
    buf = MinuteBuffer()
    buf.add(1, 600, {"p_total": 100.0, "ea_import": 5.0})
    buf.add(1, 630, {"p_total": 300.0, "ea_import": 5.2})
    assert buf.flush(659, {1: AT}) == []
    assert buf.flush(660, {1: AT}) == [(1, 600, {"p_total": 200.0, "p_total_max": 300.0, "ea_import": 5.2})]
    assert buf.flush(720, {1: AT}) == []

def test_missing_minutes_produce_no_rows():
    buf = MinuteBuffer()
    buf.add(1, 600, {"p_total": 1.0})
    buf.add(1, 900, {"p_total": 2.0})
    assert [ts for _, ts, _ in buf.flush(960, {1: AT})] == [600, 900]

def test_hour_power_factor_comes_from_power_not_average():
    rows = [{"p_total": 100.0, "s_total": 100.0, "pf_total": 1.0, "p_total_max": 120.0, "ea_import": 5.0},
            {"p_total": 300.0, "s_total": 400.0, "pf_total": 0.75, "p_total_max": 350.0, "ea_import": 5.4}]
    hour = hourly(AT, rows)
    assert (hour["p_total"], hour["pf_total"], hour["p_total_max"], hour["ea_import"]) == (200.0, 0.8, 350.0, 5.4)
```

```python
# edge/tests/test_energy.py
import pytest
from gsnl.energy import Baseline, close_hour

H = 3600

@pytest.mark.parametrize("hours,value,kwh,quality,next_value", [
    (1, 1005.0, 5.0, 0, 1005.0),    # bình thường
    (1, 1000.0, 0.0, 0, 1000.0),    # không tiêu thụ
    (4, 1020.0, 20.0, 1, 1020.0),   # mất dữ liệu 3 giờ, tổng vẫn đủ
    (1, 999.5, 0.0, 0, 1000.0),     # dao động nhẹ, giữ mốc cũ
    (1, 3.0, 3.0, 2, 3.0),          # đồng hồ bị xóa số
])
def test_close_hour(hours, value, kwh, quality, next_value):
    result = close_hour(Baseline(0, 1000.0), hours * H, value)
    assert result.kwh == pytest.approx(kwh)
    assert (result.quality, result.baseline) == (quality, Baseline(hours * H, next_value))
```

- [ ] **Step 2: Chạy, phải hỏng.** `pytest tests/test_rollup.py tests/test_energy.py -v`
- [ ] **Step 3: Viết mã.** Làm tròn 3 chữ số thập phân khi gộp. Ngưỡng dao động là 1 kWh.
- [ ] **Step 4: Chạy lại, phải đạt** → 8 passed. **Commit** `feat: add rollups and hourly energy`

### Task 6: Xét ngưỡng cảnh báo

**Files:**
- Create: `edge/gsnl/alarms.py`
- Test: `edge/tests/test_alarms.py`

**Interfaces:**
- Produces: `ThresholdTracker(op: str, threshold: float, hold_seconds: int, active: bool = False)`; `.update(ts: int, value: float | None) -> Literal["raised", "cleared"] | None`

- [ ] **Step 1: Viết test**

```python
# edge/tests/test_alarms.py
from gsnl.alarms import ThresholdTracker

def run(tracker, points):
    return [(ts, event) for ts, value in points if (event := tracker.update(ts, value))]

def test_raises_and_clears_only_after_hold_time():
    points = [(0, 90), (10, 110), (69, 110), (70, 110), (100, 110), (110, 90), (169, 90), (170, 90)]
    assert run(ThresholdTracker(">", 100, 60), points) == [(70, "raised"), (170, "cleared")]

def test_short_spike_is_ignored():
    assert run(ThresholdTracker(">", 100, 60), [(0, 110), (30, 90), (40, 110), (90, 110)]) == []

def test_lost_reading_restarts_the_wait_and_keeps_the_alarm():
    assert run(ThresholdTracker(">", 100, 60), [(0, 110), (30, None), (70, 110)]) == []
    assert run(ThresholdTracker("<", 200, 0, active=True), [(0, None), (10, 190)]) == []
```

- [ ] **Step 2: Chạy, phải hỏng.** `pytest tests/test_alarms.py -v`
- [ ] **Step 3: Viết mã. Chạy lại, phải đạt** → 3 passed. **Commit** `feat: add threshold alarms`

### Task 7: Bộ thu thập

**Files:**
- Create: `edge/gsnl/collector.py`
- Test: `edge/tests/test_collector.py`

**Interfaces:**
- Consumes: mọi thứ ở Task 1, 2, 4, 5, 6
- Produces:
  - `Clock` có `now() -> int`, `monotonic() -> float`, `synced() -> bool` (thật: file `/run/systemd/timesync/synchronized` tồn tại)
  - `Collector(db_path: Path, live_path: Path, clock: Clock, open_bus: Callable[[Row], Bus])`
  - `.poll(port_id: int) -> None`: phục vụ lệnh chờ, rồi đọc các thiết bị đến hạn trên cổng đó
  - `.tick() -> None`: ghi phút, giờ, cảnh báo, live; nạp lại cấu hình khi `config_version` đổi
  - `.run() -> None`: mỗi cổng một luồng gọi `poll`, luồng chính gọi `tick` mỗi giây; dừng gọn khi nhận SIGTERM
  - `live.json`: `{"ts": int, "devices": {uid: {"online": bool, "ts": int | null, "values": {...}, "error": str | null, "serial_no": str | null}}}`

**Quy tắc chưa nằm trong test**
- `gsnl-sync` sẽ ghi các bảng cấu hình và `command` (Task 12, 13). Collector chỉ ghi số liệu, cảnh báo và kết quả lệnh.
- Luồng cổng chỉ đọc và đưa kết quả vào hàng đợi. **Chỉ luồng chính ghi SQLite.**
- Kiểm serial khi khởi động và mỗi lần thiết bị có lại kết nối. Serial đổi thì đóng `meter_install` cũ, mở dòng mới, đặt lại mốc kWh, tạo cảnh báo `meter_changed`.
- Chạy `run_precheck` cùng lúc với kiểm serial. Không đạt thì không lưu số liệu của thiết bị đó, `error` là thông báo của precheck.
- Cụm có `every_seconds > 0` chỉ đọc khi đã đủ số giây đó kể từ lần đọc trước.
- Mốc kWh đầu tiên lấy ở lần đọc đầu tiên. Giờ không có dòng phút nào thì không ghi `energy_hourly`.
- Khởi động lại thì tính nốt các giờ đã kết thúc còn thiếu và nạp các cảnh báo đang mở.
- Khi `now()` nhỏ hơn `ts` cuối trong database: giữ tối đa 1.440 phút trong RAM kèm `monotonic()`. Khi giờ đúng trở lại, tính lại `ts = now() - (monotonic hiện tại - monotonic lúc đọc)` rồi mới ghi.

- [ ] **Step 1: Viết test** với `FakeClock` và `SerialLine` của Task 2, mỗi test một hành vi:

| Test | Kiểm |
|---|---|
| `test_minute_rows_are_written_for_each_device` | Đọc 2 thiết bị trong 60 giây → 2 dòng `sample_1m`, đúng giá trị |
| `test_same_unit_id_on_two_ports_does_not_mix` | Cổng 1 và 2 cùng địa chỉ 5, giá trị khác nhau → lưu đúng từng `device_id` |
| `test_three_failures_mark_offline_and_open_one_alarm` | 2 lần hỏng chưa báo; lần 3 `online=false`, đúng 1 cảnh báo `offline`; đọc lại được thì `ended_ts` có giá trị |
| `test_offline_device_is_retried_only_every_60_seconds` | Sau khi mất kết nối, trong 59 giây không có lần đọc nào tới thiết bị đó |
| `test_hour_close_writes_energy_from_counter` | `ea_import` từ 1000 lên 1005 qua một giờ → `kwh=5`, `meter_end=1005` |
| `test_changed_serial_resets_baseline` | Đổi serial và chỉ số từ 1000 về 10 → không có dòng kWh âm hoặc 10, có cảnh báo `meter_changed` |
| `test_test_read_command_returns_values` | Thêm `command` `test_read` → `status='done'`, `result` có `u_l1` và `serial_no` |
| `test_config_change_is_picked_up_without_restart` | Thêm thiết bị và tăng `meta.config_version` → `tick` rồi `poll` đọc được thiết bị mới |
| `test_database_failure_keeps_live_running` | Ghi SQLite ném `OperationalError` → `live.json` vẫn cập nhật, `tick` không ném lỗi, dòng chờ được ghi khi database trở lại |
| `test_clock_moving_backwards_never_writes_old_timestamps` | `now()` lùi 1 ngày → không ghi; giờ đúng lại → ghi với `ts` đã sửa |

- [ ] **Step 2: Chạy, phải hỏng.** `pytest tests/test_collector.py -v`
- [ ] **Step 3: Viết `collector.py`.** Hàng chờ ghi giữ tối đa 1.440 phút, đầy thì bỏ phút cũ nhất và ghi log.
- [ ] **Step 4: Chạy lại, phải đạt** → 10 passed. **Commit** `feat: add collector service`
- [ ] **Step 5: Chạy 1 giờ với 25 đồng hồ giả lập trên 2 cổng.** Đủ 25 dòng mỗi phút, bộ nhớ không tăng dần.

### Task 8: Xóa dữ liệu cũ trên CP2B

**Files:**
- Create: `edge/gsnl/retention.py`
- Test: `edge/tests/test_retention.py`

**Interfaces:**
- Produces: `purge(conn, now: int, free_bytes: int) -> int` (số dòng phút đã xóa); collector gọi mỗi giờ

- [ ] **Step 1: Viết test:** dòng phút đã gửi và cũ hơn `meta.minute_days` bị xóa; dòng cũ nhưng **chưa gửi** (`id` lớn hơn `sync_cursor.last_id`) còn nguyên; `free_bytes` dưới 2 GB thì xóa từng ngày cũ nhất kể cả chưa gửi, nhưng giữ 24 giờ gần nhất; `sample_1h`, `energy_hourly` đã gửi giữ 90 ngày; chưa có `sync_cursor` nào chạy thì không xóa gì khi ổ còn trống.
- [ ] **Step 2: Chạy, phải hỏng. Viết mã.** Xóa mỗi lần tối đa 5.000 dòng để không khóa database lâu. **Chạy lại, phải đạt. Commit** `feat: purge only data the server has`

---

## Chặng 3: Server nhận

Test của server chạy với PostgreSQL 16 thật trong Docker, mỗi test một transaction hoặc database sạch.

### Task 9: Khung server, database, cấp mã cho CP2B

**Files:**
- Create: `server/pyproject.toml`, `server/gsnl_server/{app,db,settings,provision}.py`, `server/migrations/0001_init.sql`
- Test: `server/tests/conftest.py`, `server/tests/test_provision.py`

**Interfaces:**
- Produces:
  - `create_app(settings: Settings, now: Callable[[], float] = time.time) -> FastAPI`; `Settings(database_url: str)` đọc từ biến môi trường `GSNL_*`
  - `migrate(conn) -> list[str]`: chạy các file chưa chạy theo thứ tự tên, ghi vào bảng `schema_migration`; nạp thêm phiên bản profile mới
  - `ensure_partitions(conn, today: date) -> None`: từ 2 tháng trước đến 2 tháng tới
  - `provision(conn, setup: dict) -> dict[str, str]`: tạo khu, CP2B, cổng, thiết bị, mạch; trả `{mã CP2B: mã kết nối}` **chỉ cho CP2B mới tạo**. Dùng để cấu hình khi chưa có web
  - `GET /api/health` → 200 khi database trả lời, 503 khi không
  - fixture `db`, `client`, `gateway_a`, `gateway_b`; hai fixture sau có `.id`, `.token`, `.device`, `.circuit` và **cùng dùng RS485-1, địa chỉ 5**

```json
{ "site": { "code": "XUONG-A", "name": "Xưởng A" },
  "gateway": { "code": "CP2B-A01", "name": "Tủ điện chính", "heartbeat_seconds": 10 },
  "ports": [ { "code": "RS485-1", "path": "/dev/ttyS2", "baudrate": 9600 } ],
  "devices": [ { "port": "RS485-1", "unit_id": 5, "profile": "at-mpm-i10", "name": "Máy nén khí", "wiring": "three_phase" } ] }
```

- [ ] **Step 1: Viết test:** `migrate` lần hai trả danh sách rỗng; `provision` chạy lại với thiết bị thêm mới thì giữ nguyên UUID cũ, tăng `config_version` và không trả lại mã; database chỉ chứa SHA-256 của mã; `three_phase` tạo mạch `total`, `three_single` tạo L1, L2, L3; Elite với `three_single` bị từ chối.
- [ ] **Step 2: Chạy, phải hỏng.** `cd server && pytest tests/test_provision.py -v`
- [ ] **Step 3: Viết mã.** Mã kết nối là `gsnl_` + `secrets.token_urlsafe(32)`. **Chạy lại, phải đạt. Commit** `feat: add server skeleton and gateway provisioning`

### Task 10: Nhận lịch sử

**Files:**
- Create: `server/gsnl_server/edge_api.py`
- Test: `server/tests/test_ingest.py`

**Interfaces:**
- Consumes: các fixture ở Task 9
- Produces: `POST /api/edge/v1/ingest/{stream}` nhận `{"rows": [...]}` nén gzip, trả `{"ack": int, "rejected": [{"id": int, "reason": str}]}`. `ack` là `id` lớn nhất trong gói. Dòng dùng `uid` là UUID thiết bị, với `energy_hourly` là UUID mạch. Lý do: `UNKNOWN_DEVICE`, `BAD_TIMESTAMP`, `BAD_ROW`

- [ ] **Step 1: Viết test**

```python
# server/tests/test_ingest.py
import gzip, json
import pytest

NOW = 1_798_455_600            # 28/12/2026, giờ của app trong test
MINUTE = NOW - NOW % 60
DAY = 86_400

def row(uid, ts=MINUTE, id=1):
    return {"id": id, "uid": uid, "ts": ts, "quality": 0, "data": {"p_total": 1.0}}

def send(client, token, rows, stream="sample_1m"):
    body = gzip.compress(json.dumps({"rows": rows}).encode())
    return client.post(f"/api/edge/v1/ingest/{stream}", content=body,
                       headers={"Authorization": f"Bearer {token}", "Content-Encoding": "gzip"})

def count(db, table="sample_1m"):
    return db.execute(f"select count(*) from {table}").fetchone()[0]

def test_sending_twice_stores_once(client, db, gateway_a):
    rows = [row(gateway_a.device, MINUTE - 60 * i, id=10 + i) for i in range(3)]
    for _ in range(2):
        assert send(client, gateway_a.token, rows).json() == {"ack": 12, "rejected": []}
    assert count(db) == 3

def test_same_port_and_address_on_two_gateways_do_not_mix(client, db, gateway_a, gateway_b):
    send(client, gateway_a.token, [row(gateway_a.device)])
    send(client, gateway_b.token, [row(gateway_b.device)])
    assert count(db) == 2

def test_a_bad_row_is_rejected_without_blocking_the_rest(client, db, gateway_a, gateway_b):
    rows = [row(gateway_b.device, id=1),
            row(gateway_a.device, MINUTE + 600, id=2),
            row(gateway_a.device, MINUTE - 41 * DAY, id=3),
            {"id": 4, "uid": gateway_a.device},
            row(gateway_a.device, id=5)]
    assert send(client, gateway_a.token, rows).json() == {"ack": 5, "rejected": [
        {"id": 1, "reason": "UNKNOWN_DEVICE"}, {"id": 2, "reason": "BAD_TIMESTAMP"},
        {"id": 3, "reason": "BAD_TIMESTAMP"}, {"id": 4, "reason": "BAD_ROW"}]}
    assert count(db) == 1

def test_backfill_reaches_the_previous_month(client, db, gateway_a):
    reply = send(client, gateway_a.token, [row(gateway_a.device, MINUTE - 39 * DAY)])
    assert reply.json()["rejected"] == []
    assert count(db) == 1

def test_energy_is_stored_per_circuit(client, db, gateway_a):
    hour = NOW - NOW % 3600
    energy = {"id": 7, "uid": gateway_a.circuit, "ts": hour, "kwh": 5.0, "meter_end": 1005.0, "quality": 0}
    assert send(client, gateway_a.token, [energy], "energy_hourly").json()["ack"] == 7
    assert db.execute("select kwh, meter_end from energy_hourly").fetchone() == (5.0, 1005.0)

def test_wrong_or_revoked_token_is_refused(client, db, gateway_a):
    assert send(client, "gsnl_sai", [row(gateway_a.device)]).status_code == 401
    db.execute("update gateway set revoked_at = now() where id = %s", (gateway_a.id,))
    assert send(client, gateway_a.token, [row(gateway_a.device)]).status_code == 401
    assert count(db) == 0

def test_oversized_body_is_refused_before_it_fills_memory(client, gateway_a):
    bomb = gzip.compress(b" " * 50_000_000)
    reply = client.post("/api/edge/v1/ingest/sample_1m", content=bomb,
                        headers={"Authorization": f"Bearer {gateway_a.token}", "Content-Encoding": "gzip"})
    assert reply.status_code == 413
```

- [ ] **Step 2: Chạy, phải hỏng.** `pytest tests/test_ingest.py -v` → 404
- [ ] **Step 3: Viết `edge_api.py`.** Giải nén theo từng đoạn, dừng khi quá 10 MB. Tối đa 500 dòng mỗi gói (422 nếu hơn). Ghi bằng `ON CONFLICT DO NOTHING` trong một giao dịch, trả lời sau khi commit. Kiểm mã trước khi đọc nội dung.
- [ ] **Step 4: Chạy lại, phải đạt** → 7 passed. **Commit** `feat: ingest history from gateways`

### Task 11: CP2B đẩy lịch sử

**Files:**
- Create: `edge/gsnl/push.py`, `edge/gsnl/server_api.py`
- Test: `edge/tests/test_push.py`, `edge/tests/test_server_api.py`

**Interfaces:**
- Produces:
  - `Unreachable(Exception)`, `Unauthorized(Exception)`
  - `push_stream(conn, stream: str, post: Callable[[str, list[dict]], dict], now: int, batch: int = 500) -> int`: gửi đến hết, trả số dòng đã được xác nhận; `Unreachable` thì dừng và để con trỏ nguyên
  - `next_delay(failures: int, rand: float) -> float`: 5, 10, 20… tối đa 300 giây, cộng `rand` × 20%
  - `ServerApi(base_url: str, token: str)` có `.ingest(stream, rows)`, `.heartbeat(body)`, `.config()`, `.alarms(rows)`, `.command_result(id, body)`

- [ ] **Step 1: Viết test**

```python
# edge/tests/test_push.py
import pytest
from gsnl.db import connect, init_db
from gsnl.push import Unreachable, next_delay, push_stream

class FakeServer:
    def __init__(self):
        self.rows, self.sizes, self.lose_acks, self.down, self.reject = {}, [], 0, False, set()

    def post(self, stream, rows):
        if self.down:
            raise Unreachable("mất mạng")
        self.sizes.append(len(rows))
        self.rows.update({(r["uid"], r["ts"]): r["data"] for r in rows if r["id"] not in self.reject})
        if self.lose_acks:
            self.lose_acks -= 1
            raise Unreachable("mất trả lời")
        return {"ack": rows[-1]["id"],
                "rejected": [{"id": r["id"], "reason": "UNKNOWN_DEVICE"} for r in rows if r["id"] in self.reject]}

@pytest.fixture
def conn(tmp_path):
    init_db(tmp_path / "gsnl.db")
    conn = connect(tmp_path / "gsnl.db")
    conn.execute("insert into serial_port(id, uid, code, path) values (1, 'p', 'RS485-1', '/dev/ttyS2')")
    conn.execute("insert into device_profile(id, code, version, name, definition) values (1, 'x', 1, 'x', '{}')")
    conn.execute("insert into device(id, uid, port_id, profile_id, unit_id, name) values (1, 'dev-1', 1, 1, 5, 'x')")
    conn.executemany("insert into sample_1m(device_id, ts, data) values (1, ?, '{\"p_total\": 1}')",
                     [(60 * i,) for i in range(1, 1201)])
    conn.commit()
    return conn

def cursor(conn):
    return conn.execute("select last_id from sync_cursor where stream = 'sample_1m'").fetchone()[0]

def test_sends_everything_in_order_in_batches(conn):
    server = FakeServer()
    assert push_stream(conn, "sample_1m", server.post, now=0) == 1200
    assert server.sizes == [500, 500, 200]
    assert server.rows["dev-1", 60] == {"p_total": 1}
    assert cursor(conn) == 1200

def test_offline_keeps_the_cursor(conn):
    server = FakeServer()
    server.down = True
    assert push_stream(conn, "sample_1m", server.post, now=0) == 0
    assert cursor(conn) == 0

def test_lost_reply_is_sent_again_without_loss(conn):
    server = FakeServer()
    server.lose_acks = 1
    assert push_stream(conn, "sample_1m", server.post, now=0) == 0
    assert cursor(conn) == 0
    assert push_stream(conn, "sample_1m", server.post, now=0) == 1200
    assert len(server.rows) == 1200

def test_rejected_row_is_recorded_and_skipped(conn):
    server = FakeServer()
    server.reject = {3}
    push_stream(conn, "sample_1m", server.post, now=99)
    assert cursor(conn) == 1200
    assert [tuple(r) for r in conn.execute("select stream, row_id, reason, ts from sync_rejected")] == [
        ("sample_1m", 3, "UNKNOWN_DEVICE", 99)]

def test_delay_doubles_up_to_five_minutes():
    assert [next_delay(n, 0.0) for n in (1, 2, 3, 7, 50)] == [5, 10, 20, 300, 300]
    assert next_delay(1, 1.0) == 6
```

  `test_server_api.py` dùng `httpx.MockTransport`: nội dung gửi đi đã nén gzip và có `Authorization`; 401 → `Unauthorized`; 5xx, quá giờ và lỗi chứng chỉ → `Unreachable`; mã kết nối không xuất hiện trong `repr` hoặc log; `base_url` bắt đầu bằng `http://` bị từ chối, trừ `localhost`.
- [ ] **Step 2: Chạy, phải hỏng.** `pytest tests/test_push.py tests/test_server_api.py -v`
- [ ] **Step 3: Viết mã.** Dời con trỏ và ghi `sync_rejected` trong cùng một giao dịch. **Chạy lại, phải đạt** (`test_push.py`: 5 passed). **Commit** `feat: push history with a durable cursor`

### Task 12: Nhịp báo và cấu hình

**Files:**
- Modify: `server/gsnl_server/edge_api.py`
- Create: `edge/gsnl/config.py`, `edge/gsnl/sync.py`
- Test: `server/tests/test_heartbeat.py`, `edge/tests/test_config.py`, `edge/tests/test_sync.py`

**Interfaces:**
- Consumes: `ServerApi`, `push_stream`, `next_delay`, `read_live`, `load_profile`
- Produces:
  - Server: `POST /api/edge/v1/heartbeat`, `GET /api/edge/v1/config` theo mục 5.2 và 5.4 của spec
  - Cấu hình: `{"version", "heartbeat_seconds", "ports": [...], "profiles": [...], "devices": [...], "circuits": [...], "alarm_rules": [...]}`, mọi phần tử có `uid`
  - Edge: `apply_config(conn, config: dict) -> None`, lỗi ném `ConfigError` và không đổi gì
  - `Sync(db_path, live_path, api: ServerApi, clock)` có `.step() -> float` trả số giây chờ đến lượt sau

- [ ] **Step 1: Viết test server:** nhịp báo cập nhật `last_seen_at`, `disk_free_mb`, `clock_skew_s`, `applied_config`, `collector_ok`, `pending_rows`, `config_error` và ghi đè `device_latest`; số cũ hơn không đè số mới hơn; thiết bị lạ bị bỏ qua, phần còn lại vẫn lưu; serial mới đóng `meter_install` cũ và mở dòng mới; cấu hình chỉ chứa thiết bị của CP2B đó, không có thiết bị đã lưu trữ.
- [ ] **Step 2: Viết test edge:**
  - áp dụng lần đầu và lần hai cùng nội dung cho cùng kết quả, `id` nội bộ không đổi
  - thiết bị không còn trong cấu hình thì có `archived_ts`, số liệu cũ còn nguyên
  - đổi địa chỉ hai thiết bị cho nhau trong một lần vẫn áp dụng được
  - profile hỏng hoặc trùng địa chỉ → `ConfigError`, `config_version` và mọi bảng giữ nguyên
  - `Sync.step` tải cấu hình khi `config_version` khác; `ConfigError` thì gửi lý do trong nhịp báo sau (`config_error`) và vẫn đẩy lịch sử
  - `live.json` cũ hơn 60 giây thì nhịp báo có `collector_ok: false` và không gửi số hiện tại
  - gửi số hiện tại trước, lịch sử sau, để khi gửi bù nhiều ngày web vẫn thấy số mới; mỗi `step` gửi tối đa 10 gói lịch sử
  - 401 thì chờ 300 giây và không xóa gì
- [ ] **Step 3: Chạy, phải hỏng. Viết mã. Chạy lại, phải đạt.** Lưu trữ thiết bị cũ và gỡ địa chỉ trước khi ghi địa chỉ mới, tất cả trong một giao dịch.
- [ ] **Step 4: Commit** `feat: add heartbeat and central configuration`

### Task 13: Cảnh báo, đọc thử từ xa, tiến trình nền

**Files:**
- Modify: `server/gsnl_server/edge_api.py`, `edge/gsnl/sync.py`, `edge/gsnl/collector.py`
- Create: `server/gsnl_server/worker.py`
- Test: `server/tests/test_alarms.py`, `server/tests/test_worker.py`, `edge/tests/test_commands.py`

**Interfaces:**
- Produces:
  - `POST /api/edge/v1/alarms` nhận `{"events": [{"uid", "transition": "raised" | "cleared", ...}]}`; `POST /api/edge/v1/commands/{id}/result`
  - `create_command(conn, gateway_id, kind, payload) -> str` cho kế hoạch 2 dùng
  - `run_once(conn, now: datetime, minute_retention_days: int = 365) -> None`; lệnh `gsnl-server worker` gọi mỗi 30 giây

- [ ] **Step 1: Viết test:**
  - collector mở hoặc đóng cảnh báo thì có đúng một dòng `alarm_outbox`; gửi lại `raised` hai lần chỉ có một cảnh báo; `cleared` đến trước `raised` vẫn ra cảnh báo đã đóng
  - lệnh `test_read` đi trọn vòng: tạo ở server → nhịp báo → collector đọc đồng hồ giả lập → kết quả về server; quá 2 phút thì `expired`; kết quả gửi cho lệnh của CP2B khác bị 404
  - CP2B im quá 3 phút (`heartbeat_seconds` ≤ 10) hoặc 10 phút (lớn hơn) mở đúng một `gateway_offline`, có liên lạc lại thì đóng; CP2B chưa từng liên lạc hoặc đã thu hồi thì không báo
  - ổ dưới 2.048 MB mở `gateway_disk_low`, trên 2.560 MB mới đóng
  - `run_once` tạo đủ bảng tháng và bỏ bảng `sample_1m` quá hạn, không đụng `sample_1h`, `energy_hourly`
- [ ] **Step 2: Chạy, phải hỏng. Viết mã. Chạy lại, phải đạt. Commit** `feat: add alarms, remote test read and worker`
- [ ] **Step 3: Chạy thử toàn tuyến trên máy lập trình** `edge/tests/test_end_to_end.py`: 2 CP2B giả lập, mỗi cái 3 đồng hồ, server và PostgreSQL thật; ngắt mạng một CP2B rồi nối lại. Số dòng hai bên bằng nhau, giá trị không lẫn.

---

## Chặng 4: Lên cloud

### Task 14: Dựng server cloud

**Cần từ chủ dự án:** máy chủ ảo (mục 10 của spec), tên miền, kho lưu bản sao. Ba thứ này do chủ dự án mua và đăng nhập.

**Files:**
- Create: `deploy/server/docker-compose.yml`, `deploy/server/Caddyfile`, `deploy/server/backup.sh`, `deploy/server/.env.example`, `docs/server.md`

- [ ] **Step 1: Viết file triển khai.** Chỉ `caddy` mở cổng 80, 443. `api`, `postgres` không có mục `ports`. Khởi động chạy `migrate` trước `api`. Mật khẩu database sinh ngẫu nhiên trong `.env`, `.env` nằm trong `.gitignore`.
- [ ] **Step 2: Chạy thử trên máy lập trình** `docker compose up`, `/api/health` trả 200.
- [ ] **Step 3: Khóa máy chủ:** SSH bằng khóa, tắt đăng nhập root và mật khẩu, tường lửa chỉ mở 22, 80, 443, tự cập nhật bản vá bảo mật.
- [ ] **Step 4: Triển khai và kiểm từ ngoài:** `https://<tên miền>/api/health` trả 200 với chứng chỉ hợp lệ; `http://` tự chuyển sang `https://`; cổng 5432 và 8000 không kết nối được từ ngoài.
- [ ] **Step 5: Sao lưu và khôi phục thử.** Bản sao mã hóa bằng `age`, khôi phục sang database trống, so số dòng từng bảng. Đặt lịch 02:00.
- [ ] **Step 6: Commit** `feat: add cloud deployment`

### Task 15: Cài lên CP2B thật và nghiệm thu

**Files:**
- Create: `deploy/cp2b/install.sh`, `deploy/cp2b/{gsnl-collector,gsnl-sync}.service`, `docs/cp2b.md`
- Modify: `edge/gsnl/cli.py` thêm `gsnl-setup`, `gsnl-status`

- [ ] **Step 1: Viết test:** `gsnl-setup` hỏi mã trên màn hình (không nhận qua tham số dòng lệnh), gọi thử server rồi mới lưu vào `/etc/gsnl/server.json` quyền 600; mã sai thì không ghi đè mã cũ. `gsnl-status` in lần đọc cuối, số dòng chờ gửi, lần gửi thành công cuối.
- [ ] **Step 2: Viết file cài đặt.** Người dùng hệ thống `gsnl` thuộc nhóm `dialout`, dữ liệu ở `/var/lib/gsnl`, live ở `/run/gsnl`, `Restart=always`. `install.sh` chạy lại được, không ghi đè database.
- [ ] **Step 3: Khóa CP2B:** đổi mật khẩu `admin` và `root`, SSH bằng khóa, tắt đăng nhập root, tường lửa chỉ mở 22 trong mạng nội bộ.
- [ ] **Step 4: Nghiệm thu trên hệ thống thật**

| Kiểm tra | Đạt khi |
|---|---|
| Rút dây mạng 24 giờ rồi cắm lại | Số dòng hai bên bằng nhau, không trùng, `device_latest` có số mới trong vòng một phút sau khi cắm lại |
| Rút điện CP2B 10 lần lúc đang ghi | `PRAGMA integrity_check` trả `ok`, tự chạy và gửi tiếp |
| Tắt server 1 giờ | Không thiếu phút nào sau khi bật lại |
| Rút dây RS485 một thiết bị | Có cảnh báo trên server, thiết bị khác không chậm đi |
| Khởi động CP2B khi chưa có mạng | Vẫn đọc và lưu, không có `ts` lùi |
| Thu hồi mã của CP2B | Server từ chối, CP2B vẫn thu số liệu |
| Chạy 7 ngày | Thiếu dưới 0,5% số phút, RAM trống trên CP2B từ 100MB |
| So kWh 7 ngày với chỉ số đồng hồ | Lệch không quá 0,1 kWh mỗi đồng hồ |

- [ ] **Step 5: Viết `docs/cp2b.md`** (lắp mới, thay CP2B hỏng, xem log). **Commit** `feat: add gateway installer`

Không cần chờ hết 7 ngày mới làm [kế hoạch 2](ke-hoach-2-webapp.md).
