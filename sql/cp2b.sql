-- Database trên CP2B (SQLite): bản sao cấu hình và kho tạm trước khi gửi về server.
-- Mọi cột *_ts là giây, giờ UTC. Chỉ đổi sang giờ Việt Nam khi hiển thị hoặc báo cáo.
-- Mỗi kết nối phải chạy: PRAGMA foreign_keys=ON; PRAGMA busy_timeout=5000; PRAGMA synchronous=NORMAL;
PRAGMA journal_mode = WAL;

CREATE TABLE meta (
  key   TEXT PRIMARY KEY,          -- schema_version, config_version, minute_days
  value TEXT NOT NULL
);
INSERT INTO meta VALUES ('schema_version', '1'), ('config_version', '0'), ('minute_days', '30');

-- ---------- Cấu hình (bản sao, server là bản chính) ----------
CREATE TABLE serial_port (
  id       INTEGER PRIMARY KEY,
  uid      TEXT NOT NULL UNIQUE,   -- UUID do server cấp
  code     TEXT NOT NULL UNIQUE,   -- RS485-1
  path     TEXT NOT NULL UNIQUE,   -- /dev/ttyS2
  baudrate INTEGER NOT NULL DEFAULT 9600 CHECK (baudrate IN (1200,2400,4800,9600,19200,38400,57600,115200)),
  parity   TEXT NOT NULL DEFAULT 'N' CHECK (parity IN ('N','E','O')),
  stopbits INTEGER NOT NULL DEFAULT 1 CHECK (stopbits IN (1,2)),
  enabled  INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0,1))
);

CREATE TABLE device_profile (
  id         INTEGER PRIMARY KEY,
  code       TEXT NOT NULL,        -- at-mpm-i10
  version    INTEGER NOT NULL,
  name       TEXT NOT NULL,
  definition TEXT NOT NULL CHECK (json_valid(definition)),
  UNIQUE (code, version)
);

CREATE TABLE device (
  id           INTEGER PRIMARY KEY,
  uid          TEXT NOT NULL UNIQUE,
  port_id      INTEGER NOT NULL REFERENCES serial_port(id),
  profile_id   INTEGER NOT NULL REFERENCES device_profile(id),
  unit_id      INTEGER NOT NULL CHECK (unit_id BETWEEN 1 AND 247),
  name         TEXT NOT NULL,
  location     TEXT,
  wiring       TEXT NOT NULL DEFAULT 'three_phase' CHECK (wiring IN ('three_phase','three_single')),
  poll_seconds INTEGER NOT NULL DEFAULT 15 CHECK (poll_seconds BETWEEN 5 AND 3600),
  enabled      INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0,1)),
  archived_ts  INTEGER             -- ngừng dùng thì lưu trữ, không xóa số liệu cũ
);
CREATE UNIQUE INDEX device_address ON device (port_id, unit_id) WHERE archived_ts IS NULL;

-- Đồng hồ vật lý đang lắp. Thay đồng hồ = đóng dòng cũ, mở dòng mới.
CREATE TABLE meter_install (
  id            INTEGER PRIMARY KEY,
  device_id     INTEGER NOT NULL REFERENCES device(id),
  serial_no     TEXT NOT NULL,
  installed_ts  INTEGER NOT NULL,
  removed_ts    INTEGER
);
CREATE UNIQUE INDEX meter_install_current ON meter_install (device_id) WHERE removed_ts IS NULL;

-- Mạch điện để làm báo cáo. three_phase: chỉ có 'total'. three_single: L1, L2, L3.
CREATE TABLE circuit (
  id        INTEGER PRIMARY KEY,
  uid       TEXT NOT NULL UNIQUE,
  device_id INTEGER NOT NULL REFERENCES device(id),
  channel   TEXT NOT NULL CHECK (channel IN ('total','L1','L2','L3')),
  name      TEXT NOT NULL,
  parent_id INTEGER REFERENCES circuit(id),   -- mạch cấp trên, để không cộng trùng
  UNIQUE (device_id, channel),
  CHECK (parent_id IS NULL OR parent_id <> id)
);

-- ---------- Số liệu ----------
-- AUTOINCREMENT: id chỉ tăng, không dùng lại, nên làm được con trỏ đồng bộ.
CREATE TABLE sample_1m (
  id        INTEGER PRIMARY KEY AUTOINCREMENT,
  device_id INTEGER NOT NULL REFERENCES device(id),
  ts        INTEGER NOT NULL CHECK (ts % 60 = 0),
  quality   INTEGER NOT NULL DEFAULT 0,       -- 0 tốt, 1 đồng hồ hệ thống chưa chắc đúng
  data      TEXT NOT NULL,
  UNIQUE (device_id, ts)
);
CREATE INDEX sample_1m_ts ON sample_1m (ts);  -- để xóa dữ liệu cũ

CREATE TABLE sample_1h (
  id        INTEGER PRIMARY KEY AUTOINCREMENT,
  device_id INTEGER NOT NULL REFERENCES device(id),
  ts        INTEGER NOT NULL CHECK (ts % 3600 = 0),
  minutes   INTEGER NOT NULL CHECK (minutes BETWEEN 1 AND 60),  -- số phút có dữ liệu
  data      TEXT NOT NULL,
  UNIQUE (device_id, ts)
);
CREATE INDEX sample_1h_ts ON sample_1h (ts);

CREATE TABLE energy_hourly (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  circuit_id INTEGER NOT NULL REFERENCES circuit(id),
  ts         INTEGER NOT NULL CHECK (ts % 3600 = 0),
  kwh        REAL NOT NULL CHECK (kwh >= 0),
  meter_end  REAL NOT NULL,                   -- chỉ số đồng hồ cuối giờ
  quality    INTEGER NOT NULL DEFAULT 0,      -- 0 tốt, 1 gồm cả lúc mất dữ liệu, 2 đồng hồ bị xóa số
  UNIQUE (circuit_id, ts)
);

-- Mốc chỉ số gần nhất đã tính, để tính kWh giờ kế tiếp.
CREATE TABLE energy_baseline (
  circuit_id INTEGER PRIMARY KEY REFERENCES circuit(id),
  ts         INTEGER NOT NULL,
  value      REAL NOT NULL
);

-- ---------- Cảnh báo ----------
CREATE TABLE alarm_rule (
  id           INTEGER PRIMARY KEY,
  uid          TEXT NOT NULL UNIQUE,
  device_id    INTEGER NOT NULL REFERENCES device(id),
  metric       TEXT NOT NULL,
  op           TEXT NOT NULL CHECK (op IN ('>','<')),
  threshold    REAL NOT NULL,
  hold_seconds INTEGER NOT NULL DEFAULT 60,
  severity     TEXT NOT NULL DEFAULT 'warning' CHECK (severity IN ('warning','critical')),
  enabled      INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0,1))
);

CREATE TABLE alarm_event (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  uid        TEXT NOT NULL UNIQUE,
  kind       TEXT NOT NULL CHECK (kind IN ('threshold','offline','meter_reset','meter_changed')),
  device_id  INTEGER NOT NULL REFERENCES device(id),
  rule_id    INTEGER REFERENCES alarm_rule(id),
  message    TEXT NOT NULL,
  started_ts INTEGER NOT NULL,
  ended_ts   INTEGER
);
CREATE INDEX alarm_event_open ON alarm_event (started_ts) WHERE ended_ts IS NULL;

-- ---------- Vận hành ----------
-- gsnl-sync nhận lệnh từ server rồi nhờ bộ thu thập làm (chỉ bộ thu thập được mở cổng RS485).
CREATE TABLE command (
  id         INTEGER PRIMARY KEY,
  uid        TEXT NOT NULL UNIQUE,
  kind       TEXT NOT NULL CHECK (kind IN ('test_read')),
  payload    TEXT NOT NULL CHECK (json_valid(payload)),
  status     TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','running','done','failed')),
  result     TEXT,
  created_ts INTEGER NOT NULL
);

-- ---------- Gửi về server ----------
CREATE TABLE sync_cursor (
  stream      TEXT PRIMARY KEY CHECK (stream IN ('sample_1m','sample_1h','energy_hourly')),
  last_id     INTEGER NOT NULL DEFAULT 0,     -- dòng cuối máy chủ đã xác nhận
  last_ok_ts  INTEGER,
  last_error  TEXT
);
INSERT INTO sync_cursor (stream) VALUES ('sample_1m'), ('sample_1h'), ('energy_hourly');

-- Cảnh báo thay đổi trạng thái (mở, đóng), nên gửi theo hàng đợi thay vì con trỏ.
CREATE TABLE alarm_outbox (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  event_uid   TEXT NOT NULL REFERENCES alarm_event(uid),
  transition  TEXT NOT NULL CHECK (transition IN ('raised','cleared')),
  UNIQUE (event_uid, transition)
);

-- Dòng máy chủ từ chối (ví dụ thiết bị không thuộc CP2B này), giữ lại để tra lỗi.
CREATE TABLE sync_rejected (
  id     INTEGER PRIMARY KEY,
  stream TEXT NOT NULL,
  row_id INTEGER NOT NULL,
  reason TEXT NOT NULL,
  ts     INTEGER NOT NULL
);
