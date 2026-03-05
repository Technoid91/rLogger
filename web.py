import os
import queue
import json
from datetime import datetime, timedelta
from functools import wraps
from flask import Flask, jsonify, request, render_template, Response, session, redirect
from dotenv import load_dotenv
from database import get_db

load_dotenv()

app = Flask(__name__)
app.secret_key = os.getenv('SECRET_KEY', 'rlogger-secret-change-me')

PASSWORD = os.getenv('WEB_PASSWORD', 'admin')
ONLINE_THRESHOLD = 60

packet_queue = queue.Queue(maxsize=500)


def push_packet(data: dict):
    try:
        packet_queue.put_nowait(data)
    except queue.Full:
        try:
            packet_queue.get_nowait()
            packet_queue.put_nowait(data)
        except Exception:
            pass


def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not session.get('auth'):
            return redirect('/login')
        return f(*args, **kwargs)
    return decorated


# ─── Авторизация ──────────────────────────────────────────────────────────────

@app.route('/login', methods=['GET', 'POST'])
def login():
    error = None
    if request.method == 'POST':
        if request.form.get('password') == PASSWORD:
            session['auth'] = True
            return redirect('/')
        error = 'Неверный пароль'
    return render_template('login.html', error=error)


@app.route('/logout')
def logout():
    session.clear()
    return redirect('/login')


# ─── Страницы ─────────────────────────────────────────────────────────────────

@app.route('/')
@login_required
def index():
    return render_template('index.html')


# ─── SSE ──────────────────────────────────────────────────────────────────────

@app.route('/api/stream')
@login_required
def stream():
    def event_stream():
        while True:
            try:
                data = packet_queue.get(timeout=30)
                yield f"data: {json.dumps(data)}\n\n"
            except queue.Empty:
                yield 'data: {"ping": true}\n\n'
    return Response(event_stream(), mimetype='text/event-stream')


# ─── API ──────────────────────────────────────────────────────────────────────

@app.route('/api/stats')
@login_required
def api_stats():
    threshold = (datetime.now() - timedelta(minutes=ONLINE_THRESHOLD)).strftime('%Y-%m-%d %H:%M:%S')
    with get_db() as conn:
        total    = conn.execute("SELECT COUNT(*) FROM devices").fetchone()[0]
        online   = conn.execute("SELECT COUNT(*) FROM devices WHERE last_seen > ?", (threshold,)).fetchone()[0]
        phones   = conn.execute("SELECT COUNT(*) FROM devices WHERE is_randomized = 1").fetchone()[0]
        assigned = conn.execute("SELECT COUNT(DISTINCT mac) FROM user_macs").fetchone()[0]
        return jsonify({'total': total, 'online': online, 'phones': phones, 'unassigned': total - assigned})


@app.route('/api/devices')
@login_required
def api_devices():
    threshold = (datetime.now() - timedelta(minutes=ONLINE_THRESHOLD)).strftime('%Y-%m-%d %H:%M:%S')
    with get_db() as conn:
        rows = conn.execute("""
            SELECT mac, hostname, ip, vendor, device_type, is_randomized, last_seen, comment, my_device,
                   CASE WHEN last_seen > ? THEN 1 ELSE 0 END as online
            FROM devices ORDER BY last_seen DESC
        """, (threshold,)).fetchall()
        return jsonify([dict(r) for r in rows])


@app.route('/api/devices/<mac>', methods=['PATCH'])
@login_required
def update_device(mac):
    data = request.json
    fields = []
    values = []
    allowed = {'comment', 'my_device', 'device_type'}
    for key in allowed:
        if key in data:
            fields.append(f"{key} = ?")
            values.append(data[key])
    if not fields:
        return jsonify({'ok': False})
    values.append(mac)
    with get_db() as conn:
        conn.execute(f"UPDATE devices SET {', '.join(fields)} WHERE mac = ?", values)
    return jsonify({'ok': True})


@app.route('/api/users')
@login_required
def api_users():
    with get_db() as conn:
        users = conn.execute("SELECT * FROM users ORDER BY name").fetchall()
        result = []
        for u in users:
            macs = conn.execute("SELECT mac FROM user_macs WHERE user_id = ?", (u['id'],)).fetchall()
            result.append({**dict(u), 'macs': [m['mac'] for m in macs]})
        return jsonify(result)


@app.route('/api/users', methods=['POST'])
@login_required
def add_user():
    data = request.json
    with get_db() as conn:
        conn.execute("INSERT INTO users (name) VALUES (?)", (data['name'],))
    return jsonify({'ok': True})


@app.route('/api/users/<int:user_id>', methods=['DELETE'])
@login_required
def delete_user(user_id):
    with get_db() as conn:
        conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
    return jsonify({'ok': True})


@app.route('/api/assign', methods=['POST'])
@login_required
def assign():
    data = request.json
    mac = data['mac']
    user_id = data.get('user_id')
    with get_db() as conn:
        conn.execute("DELETE FROM user_macs WHERE mac = ?", (mac,))
        if user_id:
            conn.execute("INSERT INTO user_macs (user_id, mac) VALUES (?, ?)", (user_id, mac))
    return jsonify({'ok': True})


@app.route('/api/packets')
@login_required
def api_packets():
    limit = request.args.get('limit', 200, type=int)
    mac = request.args.get('mac')
    pkt_type = request.args.get('type')

    query = "SELECT ts, mac, pkt_type, service FROM packets"
    conditions = []
    values = []

    if mac:
        conditions.append("mac = ?")
        values.append(mac)
    if pkt_type:
        conditions.append("pkt_type = ?")
        values.append(pkt_type)
    if conditions:
        query += " WHERE " + " AND ".join(conditions)

    query += " ORDER BY ts DESC LIMIT ?"
    values.append(limit)

    with get_db() as conn:
        rows = conn.execute(query, values).fetchall()
        return jsonify([dict(r) for r in rows])


@app.route('/api/device_types')
@login_required
def api_device_types():
    with get_db() as conn:
        rows = conn.execute("SELECT name, color FROM device_types ORDER BY name").fetchall()
        return jsonify([dict(r) for r in rows])


@app.route('/api/device_types', methods=['POST'])
@login_required
def add_device_type():
    data = request.json
    name = data.get('name', '').strip().lower()
    color = data.get('color', '444444').strip().lstrip('#')
    if not name:
        return jsonify({'ok': False})
    with get_db() as conn:
        conn.execute("INSERT OR IGNORE INTO device_types (name, color) VALUES (?, ?)", (name, color))
    return jsonify({'ok': True})


@app.route('/api/device_types/<name>', methods=['DELETE'])
@login_required
def delete_device_type(name):
    if name == 'unknown':
        return jsonify({'ok': False, 'error': 'cannot delete unknown'})
    with get_db() as conn:
        conn.execute("DELETE FROM device_types WHERE name = ?", (name,))
    return jsonify({'ok': True})


@app.route('/api/device_types/<name>', methods=['PATCH'])
@login_required
def update_device_type(name):
    data = request.json
    color = data.get('color', '').strip().lstrip('#')
    if not color:
        return jsonify({'ok': False})
    with get_db() as conn:
        conn.execute("UPDATE device_types SET color = ? WHERE name = ?", (color, name))
    return jsonify({'ok': True})

@app.route('/api/devices/<mac>/services')
@login_required
def device_services(mac):
    with get_db() as conn:
        rows = conn.execute(
            "SELECT service FROM device_services WHERE mac = ? ORDER BY service",
            (mac,)
        ).fetchall()
        return jsonify([r['service'] for r in rows])


if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5001, debug=False)