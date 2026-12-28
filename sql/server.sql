-- Database trên server (PostgreSQL 16).

-- ---------- Tổ chức ----------
CREATE TABLE site (
  id       uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  code     text NOT NULL UNIQUE,             -- XUONG-A
  name     text NOT NULL,
  timezone text NOT NULL DEFAULT 'Asia/Ho_Chi_Minh'
);

CREATE TABLE gateway (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  site_id        uuid NOT NULL REFERENCES site(id),
  code           text NOT NULL UNIQUE,       -- CP2B-A01
  name           text NOT NULL,
  token_hash     text NOT NULL UNIQUE,       -- SHA-256, mã gốc chỉ hiện một lần
  config_version integer NOT NULL DEFAULT 1, -- tăng mỗi khi cấu hình đổi
  applied_config integer,                    -- bản CP2B đang chạy
  app_version    text,
  last_seen_at   timestamptz,
  disk_free_mb   integer,
  clock_skew_s   integer,
  collector_ok   boolean,                   -- bộ thu thập trên CP2B còn chạy không
  pending_rows   integer,                   -- số dòng CP2B chưa gửi
  config_error   text,                      -- lý do CP2B không áp dụng được cấu hình mới
  heartbeat_seconds integer NOT NULL DEFAULT 10 CHECK (heartbeat_seconds BETWEEN 5 AND 300), -- 60 nếu dùng 4G
  revoked_at     timestamptz
);

-- ---------- Cấu hình ----------
CREATE TABLE serial_port (
  id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  gateway_id uuid NOT NULL REFERENCES gateway(id),
  code       text NOT NULL,
  path       text NOT NULL,
  baudrate   integer NOT NULL DEFAULT 9600,
  parity     char(1) NOT NULL DEFAULT 'N' CHECK (parity IN ('N','E','O')),
  stopbits   smallint NOT NULL DEFAULT 1 CHECK (stopbits IN (1,2)),
  enabled    boolean NOT NULL DEFAULT true,
  UNIQUE (gateway_id, code),
  UNIQUE (gateway_id, path)
);

CREATE TABLE device_profile (
  id         integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  code       text NOT NULL,
  version    integer NOT NULL,
  name       text NOT NULL,
  definition jsonb NOT NULL,
  UNIQUE (code, version)
);

CREATE TABLE device (
  id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  port_id      uuid NOT NULL REFERENCES serial_port(id),
  profile_id   integer NOT NULL REFERENCES device_profile(id),
  unit_id      smallint NOT NULL CHECK (unit_id BETWEEN 1 AND 247),
  name         text NOT NULL,
  location     text,
  wiring       text NOT NULL DEFAULT 'three_phase' CHECK (wiring IN ('three_phase','three_single')),
  poll_seconds integer NOT NULL DEFAULT 15 CHECK (poll_seconds BETWEEN 5 AND 3600),
  enabled      boolean NOT NULL DEFAULT true,
  archived_at  timestamptz
);
CREATE UNIQUE INDEX device_address ON device (port_id, unit_id) WHERE archived_at IS NULL;

CREATE TABLE meter_install (
  id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  device_id    uuid NOT NULL REFERENCES device(id),
  serial_no    text NOT NULL,
  installed_at timestamptz NOT NULL,
  removed_at   timestamptz
);
CREATE UNIQUE INDEX meter_install_current ON meter_install (device_id) WHERE removed_at IS NULL;

CREATE TABLE circuit (
  id        uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  device_id uuid NOT NULL REFERENCES device(id),
  channel   text NOT NULL CHECK (channel IN ('total','L1','L2','L3')),
  name      text NOT NULL,
  parent_id uuid REFERENCES circuit(id),
  UNIQUE (device_id, channel),
  CHECK (parent_id IS DISTINCT FROM id)
);

-- ---------- Số liệu ----------
-- Số mới nhất, ghi đè liên tục.
CREATE TABLE device_latest (
  device_id  uuid PRIMARY KEY REFERENCES device(id),
  ts         timestamptz,
  online     boolean NOT NULL,
  data       jsonb,
  last_error text
);

-- Chia theo tháng: xóa dữ liệu cũ chỉ là bỏ một bảng con.
CREATE TABLE sample_1m (
  device_id uuid NOT NULL REFERENCES device(id),
  ts        timestamptz NOT NULL,
  quality   smallint NOT NULL DEFAULT 0,
  data      jsonb NOT NULL,
  PRIMARY KEY (device_id, ts)
) PARTITION BY RANGE (ts);

CREATE TABLE sample_1h (
  device_id uuid NOT NULL REFERENCES device(id),
  ts        timestamptz NOT NULL,
  minutes   smallint NOT NULL CHECK (minutes BETWEEN 1 AND 60),
  data      jsonb NOT NULL,
  PRIMARY KEY (device_id, ts)
);

CREATE TABLE energy_hourly (
  circuit_id uuid NOT NULL REFERENCES circuit(id),
  ts         timestamptz NOT NULL,
  kwh        double precision NOT NULL CHECK (kwh >= 0),
  meter_end  double precision NOT NULL,
  quality    smallint NOT NULL DEFAULT 0,
  PRIMARY KEY (circuit_id, ts)
);

-- Tạo bảng con cho một tháng. Tiến trình nền gọi hằng ngày, từ 2 tháng trước (để nhận số gửi bù) đến 2 tháng tới.
CREATE FUNCTION ensure_sample_partition(month date) RETURNS void LANGUAGE plpgsql AS $$
DECLARE
  first date := date_trunc('month', month)::date;
BEGIN
  EXECUTE format(
    'CREATE TABLE IF NOT EXISTS %I PARTITION OF sample_1m FOR VALUES FROM (%L) TO (%L)',
    'sample_1m_' || to_char(first, 'YYYY_MM'),
    first::text || ' 00:00:00+00',
    (first + interval '1 month')::date::text || ' 00:00:00+00');
END $$;

-- ---------- Cảnh báo ----------
CREATE TABLE alarm_rule (
  id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  device_id    uuid NOT NULL REFERENCES device(id),
  metric       text NOT NULL,
  op           text NOT NULL CHECK (op IN ('>','<')),
  threshold    double precision NOT NULL,
  hold_seconds integer NOT NULL DEFAULT 60,
  severity     text NOT NULL DEFAULT 'warning' CHECK (severity IN ('warning','critical')),
  enabled      boolean NOT NULL DEFAULT true
);

CREATE TABLE alarm_event (
  id         uuid PRIMARY KEY,               -- do CP2B sinh; cảnh báo về CP2B do server sinh
  kind       text NOT NULL CHECK (kind IN ('threshold','offline','meter_reset','meter_changed','gateway_offline','gateway_disk_low')),
  gateway_id uuid NOT NULL REFERENCES gateway(id),
  device_id  uuid REFERENCES device(id),
  rule_id    uuid REFERENCES alarm_rule(id) ON DELETE SET NULL,
  message    text NOT NULL,
  started_at timestamptz NOT NULL,
  ended_at   timestamptz,
  acked_at   timestamptz,
  acked_by   text
);
CREATE INDEX alarm_event_open ON alarm_event (started_at) WHERE ended_at IS NULL;

-- ---------- Vận hành ----------
CREATE TABLE gateway_command (
  id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  gateway_id uuid NOT NULL REFERENCES gateway(id),
  kind       text NOT NULL CHECK (kind IN ('test_read')),
  payload    jsonb NOT NULL,
  status     text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','sent','done','failed','expired')),
  result     jsonb,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX gateway_command_pending ON gateway_command (gateway_id) WHERE status = 'pending';

CREATE TABLE app_user (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  username      text NOT NULL UNIQUE,
  password_hash text NOT NULL,
  role          text NOT NULL CHECK (role IN ('admin','operator','viewer')),
  disabled      boolean NOT NULL DEFAULT false
);

-- operator và viewer chỉ thấy các khu được cấp. admin thấy tất cả.
CREATE TABLE user_site (
  user_id uuid NOT NULL REFERENCES app_user(id) ON DELETE CASCADE,
  site_id uuid NOT NULL REFERENCES site(id) ON DELETE CASCADE,
  PRIMARY KEY (user_id, site_id)
);

CREATE TABLE user_session (
  token_hash text PRIMARY KEY,
  user_id    uuid NOT NULL REFERENCES app_user(id) ON DELETE CASCADE,
  expires_at timestamptz NOT NULL
);

CREATE TABLE audit_log (
  id     bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  at     timestamptz NOT NULL DEFAULT now(),
  actor  text NOT NULL,
  action text NOT NULL,
  detail jsonb
);
