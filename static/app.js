let users = [];
let devices = [];
let deviceTypes = [];
let paused = false;
let hideMyPackets = false;
let packetCount = 0;
const MAX_PACKETS = 200;

// ─── Загрузка данных ──────────────────────────────────────────────────

async function loadAll() {
  const [d, u, s, t] = await Promise.all([
    fetch('/api/devices').then(r => r.json()),
    fetch('/api/users').then(r => r.json()),
    fetch('/api/stats').then(r => r.json()),
    fetch('/api/device_types').then(r => r.json()),
  ]);
  devices = d;
  users = u;
  deviceTypes = t;
  renderStats(s);
  renderDevices();
  renderUsers();
  renderDeviceTypes();
}

// ─── Статистика ───────────────────────────────────────────────────────

function renderStats(s) {
  document.getElementById('stats').innerHTML = `
    <div class="stat"><span>${s.online}</span>онлайн</div>
    <div class="stat"><span>${s.total}</span>устройств</div>
    <div class="stat"><span>${s.phones}</span>телефонов/планшетов</div>
    <div class="stat"><span>${s.unassigned}</span>без жильца</div>
  `;
}

// ─── Устройства ───────────────────────────────────────────────────────

function timeAgo(dt) {
  if (!dt) return '—';
  const diff = Math.floor((Date.now() - new Date(dt + 'Z')) / 60000);
  if (diff < 1)    return 'только что';
  if (diff < 60)   return diff + ' мин назад';
  if (diff < 1440) return Math.floor(diff / 60) + 'ч назад';
  return Math.floor(diff / 1440) + 'д назад';
}

function renderDevices() {
  const hideMyDevices = document.getElementById('hide-my-devices')?.checked;
  const tbody = document.querySelector('#devices-table tbody');
  const filtered = hideMyDevices ? devices.filter(d => !d.my_device) : devices;

  if (!filtered.length) {
    tbody.innerHTML = '<tr><td colspan="9" class="empty">нет данных</td></tr>';
    return;
  }

  tbody.innerHTML = filtered.map(d => {
    const owner = users.find(u => u.macs && u.macs.includes(d.mac));
    const t = deviceTypes.find(t => t.name === d.device_type);
    const color = t ? t.color : '444444';
    const typeOptions = deviceTypes.map(t =>
      `<option value="${t.name}"${d.device_type === t.name ? ' selected' : ''}>${t.name}</option>`
    ).join('');
    return `<tr>
      <td><span class="dot ${d.online ? 'online' : 'offline'}"></span></td>
      <td class="cell-mac">${d.mac}${d.is_randomized ? '<span class="rand">~</span>' : ''}</td>
      <td class="cell-vendor">${d.vendor || '<span class="cell-empty">—</span>'}</td>
      <td>${d.hostname || '<span class="cell-empty">—</span>'}</td>
      <td>
        <select class="type-select" style="color:#${color}" onchange="updateDevice('${d.mac}', {device_type: this.value})">
          ${typeOptions}
        </select>
      </td>
      <td class="cell-time">${timeAgo(d.last_seen)}</td>
      <td>
        <input type="checkbox" ${d.my_device ? 'checked' : ''}
               onchange="updateDevice('${d.mac}', {my_device: this.checked})">
      </td>
      <td>
        <input type="text" class="comment-input" value="${d.comment || ''}"
               placeholder="—"
               onblur="updateDevice('${d.mac}', {comment: this.value})"
               onkeydown="if(event.key==='Enter') this.blur()">
      </td>
      <td>
        <select onchange="assignUser('${d.mac}', this.value)">
          <option value="">—</option>
          ${users.map(u => `<option value="${u.id}"${owner && owner.id === u.id ? ' selected' : ''}>${u.name}</option>`).join('')}
        </select>
      </td>
    </tr>`;
  }).join('');
}

// ─── Жильцы ───────────────────────────────────────────────────────────

function renderUsers() {
  const tbody = document.querySelector('#users-table tbody');
  if (!users.length) {
    tbody.innerHTML = '<tr><td colspan="4" class="empty">нет жильцов</td></tr>';
    return;
  }
  tbody.innerHTML = users.map(u => {
    const macs = u.macs || [];
    const online = macs.some(mac => (devices.find(d => d.mac === mac) || {}).online);
    return `<tr>
      <td><span class="dot ${online ? 'online' : 'offline'}"></span></td>
      <td>${u.name}</td>
      <td>${macs.length
        ? macs.map(m => `<span class="mac-tag">${m}</span>`).join('')
        : '<span class="cell-empty">нет устройств</span>'
      }</td>
      <td><button class="danger" onclick="deleteUser(${u.id})">удалить</button></td>
    </tr>`;
  }).join('');
}

// ─── Настройки — типы устройств ───────────────────────────────────────

function renderDeviceTypes() {
  const tbody = document.querySelector('#types-table tbody');
  if (!deviceTypes.length) {
    tbody.innerHTML = '<tr><td colspan="3" class="empty">нет типов</td></tr>';
    return;
  }
  tbody.innerHTML = deviceTypes.map(t => `<tr>
    <td><span class="badge" style="background:#${t.color}22;color:#${t.color}">${t.name}</span></td>
    <td>
      <input type="text" class="color-input" value="${t.color}" maxlength="6"
             onblur="updateDeviceTypeColor('${t.name}', this.value)"
             onkeydown="if(event.key==='Enter') this.blur()">
    </td>
    <td>${t.name !== 'unknown' ? `<button class="danger" onclick="deleteDeviceType('${t.name}')">удалить</button>` : ''}</td>
  </tr>`).join('');
}

async function addDeviceType() {
  const nameInput = document.getElementById('new-type-name');
  const colorInput = document.getElementById('new-type-color');
  const name = nameInput.value.trim().toLowerCase();
  const color = colorInput.value.trim().replace('#', '') || '444444';
  if (!name) return;
  await fetch('/api/device_types', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({name, color})
  });
  nameInput.value = '';
  colorInput.value = '';
  loadAll();
}

async function deleteDeviceType(name) {
  if (!confirm(`Удалить тип "${name}"?`)) return;
  await fetch(`/api/device_types/${name}`, {method: 'DELETE'});
  loadAll();
}

async function updateDeviceTypeColor(name, color) {
  color = color.trim().replace('#', '');
  if (!color) return;
  await fetch(`/api/device_types/${name}`, {
    method: 'PATCH',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({color})
  });
  loadAll();
}

// ─── Пакеты (SSE) ─────────────────────────────────────────────────────

function initStream() {
  const es = new EventSource('/api/stream');
  es.onmessage = (e) => {
    const data = JSON.parse(e.data);
    if (data.ping || paused) return;
    if (hideMyPackets) {
      const dev = devices.find(d => d.mac === data.mac);
      if (dev && dev.my_device) return;
    }
    addPacketRow(data);
  };
  es.onerror = () => {
    setTimeout(initStream, 3000);
    es.close();
  };
}

function addPacketRow(p) {
  const tbody = document.querySelector('#packets-table tbody');
  while (tbody.rows.length >= MAX_PACKETS) {
    tbody.deleteRow(tbody.rows.length - 1);
  }
  const tr = document.createElement('tr');
  tr.innerHTML = `
    <td class="cell-time">${p.time}</td>
    <td><span class="pkt-type-${p.type}">${p.type}</span></td>
    <td class="cell-mac">${p.mac}</td>
    <td>${p.hostname || '<span class="cell-empty">—</span>'}</td>
    <td class="cell-service">${p.service || '<span class="cell-empty-dark">—</span>'}</td>
  `;
  tbody.insertBefore(tr, tbody.firstChild);
  packetCount++;
  document.getElementById('packet-count').textContent = packetCount + ' пакетов';
}

function clearPackets() {
  document.querySelector('#packets-table tbody').innerHTML = '';
  packetCount = 0;
  document.getElementById('packet-count').textContent = '0 пакетов';
}

function togglePause(checkbox) {
  paused = checkbox.checked;
}

function toggleHideMyPackets(checkbox) {
  hideMyPackets = checkbox.checked;
}

// ─── Табы ─────────────────────────────────────────────────────────────

function showTab(name) {
  document.querySelectorAll('.tab').forEach((t, i) =>
    t.classList.toggle('active', ['devices', 'users', 'packets', 'settings'][i] === name));
  document.querySelectorAll('.panel').forEach(p => p.classList.remove('active'));
  document.getElementById(name).classList.add('active');
}

// ─── Действия ─────────────────────────────────────────────────────────

async function addUser() {
  const input = document.getElementById('new-user-name');
  const name = input.value.trim();
  if (!name) return;
  await fetch('/api/users', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({name})
  });
  input.value = '';
  loadAll();
}

async function deleteUser(id) {
  if (!confirm('Удалить жильца?')) return;
  await fetch(`/api/users/${id}`, {method: 'DELETE'});
  loadAll();
}

async function assignUser(mac, userId) {
  await fetch('/api/assign', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({mac, user_id: userId || null})
  });
  loadAll();
}

async function updateDevice(mac, data) {
  await fetch(`/api/devices/${mac}`, {
    method: 'PATCH',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(data)
  });
  await loadAll();
}

// ─── Инициализация ────────────────────────────────────────────────────

loadAll();
setInterval(loadAll, 30000);
initStream();