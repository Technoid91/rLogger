import sqlite3
import os
from datetime import datetime, timedelta
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

DB_PATH = Path(__file__).parent / "monitor.db"
SESSION_GAP = 60

try:
    LOG_RETENTION_DAYS = int(os.getenv('LOG_RETENTION_DAYS', 7))
except ValueError:
    LOG_RETENTION_DAYS = 7


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    with get_db() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS users (
                id   INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS devices (
                mac           TEXT PRIMARY KEY,
                ip TEXT,
                hostname      TEXT,
                vendor        TEXT,
                device_type   TEXT DEFAULT 'unknown',
                is_randomized BOOLEAN DEFAULT 0,
                last_seen     DATETIME,
                comment       TEXT,
                my_device     BOOLEAN DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS user_macs (
                user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
                mac     TEXT REFERENCES devices(mac) ON DELETE CASCADE,
                PRIMARY KEY (user_id, mac)
            );

            CREATE TABLE IF NOT EXISTS sessions (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                mac        TEXT REFERENCES devices(mac),
                started_at DATETIME,
                last_seen  DATETIME,
                ended_at   DATETIME
            );

            CREATE TABLE IF NOT EXISTS packets (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                ts         DATETIME NOT NULL,
                mac        TEXT NOT NULL,
                pkt_type   TEXT NOT NULL,
                service    TEXT
            );
            
            CREATE TABLE IF NOT EXISTS device_types (
                name TEXT PRIMARY KEY,
                color TEXT DEFAULT '444444'
            );

            INSERT OR IGNORE INTO device_types (name, color) VALUES
                ('unknown', '444444');
                
            CREATE TABLE IF NOT EXISTS device_services (
                mac     TEXT REFERENCES devices(mac) ON DELETE CASCADE,
                service TEXT,
                PRIMARY KEY (mac, service)
            );

            CREATE INDEX IF NOT EXISTS idx_sessions_mac      ON sessions(mac);
            CREATE INDEX IF NOT EXISTS idx_sessions_ended_at ON sessions(ended_at);
            CREATE INDEX IF NOT EXISTS idx_devices_last_seen ON devices(last_seen);
            CREATE INDEX IF NOT EXISTS idx_packets_ts        ON packets(ts);
            CREATE INDEX IF NOT EXISTS idx_packets_mac       ON packets(mac);
        """)


def get_vendor(mac: str) -> str:
    try:
        from manuf import manuf
        p = manuf.MacParser()
        result = p.get_manuf(mac)
        return result or ''
    except Exception:
        return ''


def is_randomized_mac(mac: str) -> bool:
    try:
        return bool(int(mac.split(':')[0], 16) & 0x02)
    except Exception:
        return False


def upsert_device(conn, mac: str, hostname: str = None, ip: str = None):
    now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    existing = conn.execute("SELECT * FROM devices WHERE mac = ?", (mac,)).fetchone()

    if existing:
        new_hostname = existing['hostname']
        if hostname and (not new_hostname or len(hostname) > len(new_hostname)):
            new_hostname = hostname
        new_ip = ip or existing['ip']
        conn.execute(
            "UPDATE devices SET hostname = ?, ip = ?, last_seen = ? WHERE mac = ?",
            (new_hostname, new_ip, now, mac)
        )
    else:
        vendor = get_vendor(mac)
        conn.execute(
            "INSERT INTO devices (mac, hostname, vendor, device_type, ip, is_randomized, last_seen) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (mac, hostname, vendor, 'unknown', ip, is_randomized_mac(mac), now)
        )


def log_packet(conn, mac: str, pkt_type: str, service: str = None):
    now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    conn.execute(
        "INSERT INTO packets (ts, mac, pkt_type, service) VALUES (?, ?, ?, ?)",
        (now, mac, pkt_type, service or None)
    )


def update_session(conn, mac: str):
    now = datetime.now()
    now_str = now.strftime('%Y-%m-%d %H:%M:%S')
    threshold = (now - timedelta(minutes=SESSION_GAP)).strftime('%Y-%m-%d %H:%M:%S')

    active = conn.execute(
        "SELECT id, last_seen FROM sessions WHERE mac = ? AND ended_at IS NULL ORDER BY id DESC LIMIT 1",
        (mac,)
    ).fetchone()

    if active:
        if active['last_seen'] < threshold:
            conn.execute("UPDATE sessions SET ended_at = last_seen WHERE id = ?", (active['id'],))
            conn.execute("INSERT INTO sessions (mac, started_at, last_seen) VALUES (?, ?, ?)", (mac, now_str, now_str))
        else:
            conn.execute("UPDATE sessions SET last_seen = ? WHERE id = ?", (now_str, active['id']))
    else:
        conn.execute("INSERT INTO sessions (mac, started_at, last_seen) VALUES (?, ?, ?)", (mac, now_str, now_str))


def close_stale_sessions():
    threshold = (datetime.now() - timedelta(minutes=SESSION_GAP)).strftime('%Y-%m-%d %H:%M:%S')
    with get_db() as conn:
        conn.execute(
            "UPDATE sessions SET ended_at = last_seen WHERE ended_at IS NULL AND last_seen < ?",
            (threshold,)
        )


def purge_old_packets():
    cutoff = (datetime.now() - timedelta(days=LOG_RETENTION_DAYS)).strftime('%Y-%m-%d %H:%M:%S')
    with get_db() as conn:
        conn.execute("DELETE FROM packets WHERE ts < ?", (cutoff,))


def log_service(conn, mac: str, service: str):
    if not service:
        return
    conn.execute(
        "INSERT OR IGNORE INTO device_services (mac, service) VALUES (?, ?)",
        (mac, service)
    )