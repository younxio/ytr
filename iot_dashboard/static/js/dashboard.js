/* dashboard.js — IoTHub live dashboard */

let allLibrary = [];
let addedIds   = new Set();
let activeFilter = 'all';
let updateCount  = 0;
let historyChart = null;
let projectStatusInterval = null;

// ── Init ──────────────────────────────────────────────
document.addEventListener('DOMContentLoaded', () => {
  // Build set of already-added component IDs
  document.querySelectorAll('.comp-card').forEach(el => {
    addedIds.add(el.dataset.id);
  });

  connectSSE();
  
  // Start polling for project status (online/offline)
  fetchProjectStatus();
  projectStatusInterval = setInterval(fetchProjectStatus, 30000); // Poll every 30s

  // Initialize drag and drop
  initDragAndDrop();

  // Close dropdowns on outside click
  document.addEventListener('click', (e) => {
    if (!e.target.closest('.comp-menu')) {
      document.querySelectorAll('.dropdown.open').forEach(d => d.classList.remove('open'));
    }
  });
});

// ── Project Status (Online/Offline) ───────────────────
async function fetchProjectStatus() {
  try {
    const res = await fetch(`/api/project/${PROJECT_ID}/status`);
    if (!res.ok) return;
    const status = await res.json();
    
    const dot = document.getElementById('conn-dot');
    const label = document.getElementById('conn-label');
    
    if (status.is_online) {
      dot.classList.remove('offline');
      dot.classList.add('live');
      dot.classList.add('online');
      label.textContent = 'Online';
      label.title = 'Last seen: ' + (status.last_seen || 'unknown');
    } else {
      dot.classList.remove('live', 'online');
      dot.classList.add('offline');
      const lastSeen = status.last_seen ? new Date(status.last_seen).toLocaleString() : 'Never';
      label.textContent = 'Offline';
      label.title = 'Last seen: ' + lastSeen;
    }
  } catch (e) {
    console.error('Failed to fetch project status:', e);
  }
}

// ── SSE Live Updates ──────────────────────────────────
function connectSSE() {
  const src = new EventSource(`/api/stream/${PROJECT_ID}`);

  src.onmessage = (e) => {
    if (!e.data || e.data === '{}') return;
    const msg = JSON.parse(e.data);

    if (msg.type === 'readings') {
      setConnected(true);
      msg.data.forEach(r => applyReading(r.component_id, r.value, r.recorded_at));
    }
    if (msg.type === 'command') {
      showCommandFeedback(msg.component_id, msg.action, msg.value);
    }
  };

  src.onerror = () => setConnected(false);
}

function setConnected(ok) {
  const dot   = document.getElementById('conn-dot');
  const label = document.getElementById('conn-label');
  if (ok) {
    dot.classList.add('live');
    label.textContent = 'Live';
  } else {
    dot.classList.remove('live');
    label.textContent = 'Disconnected';
  }
}

function applyReading(cid, value, ts) {
  updateCount++;
  document.getElementById('stat-updates').textContent = updateCount;

  const valEl  = document.getElementById(`val-${cid}`);
  const timeEl = document.getElementById(`time-${cid}`);
  const card   = document.getElementById(`card-${cid}`);
  if (!card) return;

  const type = card.dataset.type;

  // Update value display
  if (valEl) {
    if (type === 'toggle') {
      valEl.textContent = value === '1' ? 'ON' : 'OFF';
      const btn = document.getElementById(`toggle-${cid}`);
      if (btn) btn.classList.toggle('active', value === '1');
    } else if (type === 'slider') {
      valEl.textContent = parseFloat(value).toFixed(1);
      const slider = card.querySelector('.slider');
      if (slider) slider.value = value;
    } else {
      valEl.textContent = isNaN(value) ? value : parseFloat(value).toFixed(2);
    }

    // Flash animation
    valEl.classList.add('flash');
    setTimeout(() => valEl.classList.remove('flash'), 600);
  }

  if (timeEl) {
    timeEl.textContent = ts ? ts.slice(0, 19).replace('T', ' ') : 'just now';
  }
}

function showCommandFeedback(cid, action, value) {
  // Quick visual feedback for actuator commands
  const card = document.getElementById(`card-${cid}`);
  if (!card) return;
  card.style.boxShadow = '0 0 16px rgba(99,102,241,0.5)';
  setTimeout(() => { card.style.boxShadow = ''; }, 800);
}

// ── Controls ──────────────────────────────────────────
function sendToggle(cid, btn) {
  const isOn = btn.classList.toggle('active');
  const val  = document.getElementById(`val-${cid}`);
  if (val) val.textContent = isOn ? 'ON' : 'OFF';
  apiFetch('/api/control', {
    method: 'POST',
    body: JSON.stringify({
      project_id: PROJECT_ID,
      component_id: cid,
      action: 'set',
      value: isOn ? '1' : '0'
    })
  });
}

function sliderInput(cid, value) {
  const el = document.getElementById(`val-${cid}`);
  if (el) el.textContent = parseFloat(value).toFixed(0);
}

let sliderTimers = {};
function sendSlider(cid, value) {
  clearTimeout(sliderTimers[cid]);
  sliderTimers[cid] = setTimeout(() => {
    apiFetch('/api/control', {
      method: 'POST',
      body: JSON.stringify({
        project_id: PROJECT_ID,
        component_id: cid,
        action: 'set',
        value: value
      })
    });
  }, 300);
}

function sendText(cid) {
  const el = document.getElementById(`text-${cid}`);
  if (!el || !el.value.trim()) return;
  apiFetch('/api/control', {
    method: 'POST',
    body: JSON.stringify({
      project_id: PROJECT_ID,
      component_id: cid,
      action: 'display',
      value: el.value.trim()
    })
  });
  el.value = '';
}

function sendColor(cid, hex) {
  apiFetch('/api/control', {
    method: 'POST',
    body: JSON.stringify({
      project_id: PROJECT_ID,
      component_id: cid,
      action: 'color',
      value: hex
    })
  });
}

// ── Library Modal ─────────────────────────────────────
async function openLibraryModal() {
  document.getElementById('library-modal').style.display = 'flex';
  if (allLibrary.length === 0) {
    allLibrary = await apiFetch('/api/library');
  }
  renderLibraryModal();
}

function closeLibraryModal() {
  document.getElementById('library-modal').style.display = 'none';
}

function closeModal(e) {
  if (e.target === e.currentTarget) e.currentTarget.style.display = 'none';
}

function renderLibraryModal() {
  const grid  = document.getElementById('lib-grid');
  const query = (document.getElementById('lib-search')?.value || '').toLowerCase();

  const filtered = allLibrary.filter(c => {
    const catOk  = activeFilter === 'all' || c.category === activeFilter;
    const nameOk = c.name.toLowerCase().includes(query) || c.id.includes(query);
    return catOk && nameOk;
  });

  if (filtered.length === 0) {
    grid.innerHTML = '<div class="loading">No components match your search.</div>';
    return;
  }

  grid.innerHTML = filtered.map(c => {
    const isAdded = addedIds.has(c.id);
    return `
    <div class="lib-item ${isAdded ? 'added' : ''}"
         onclick="${isAdded ? '' : `addComponent('${c.id}')`}"
         title="${c.description}">
      <div class="lib-item-color-bar" style="background:${c.color}"></div>
      <div class="lib-item-name">${c.name}</div>
      <div class="lib-item-id">${c.id}</div>
      <div class="lib-item-desc">${c.description}</div>
      <div style="margin-top:6px">
        <span class="comp-badge ${c.category === 'sensor' ? 'badge-sensor' : 'badge-actuator'}">${c.category}</span>
        ${isAdded ? '<span style="font-size:10px;color:var(--success);margin-left:6px">✓ Added</span>' : ''}
      </div>
    </div>`;
  }).join('');
}

function filterLibrary(q) { renderLibraryModal(); }

function setFilter(f, btn) {
  activeFilter = f;
  document.querySelectorAll('.lib-filters .filter-btn').forEach(b => b.classList.remove('active'));
  btn.classList.add('active');
  renderLibraryModal();
}

async function addComponent(cid) {
  const res = await apiFetch(`/api/project/${PROJECT_ID}/components`, {
    method: 'POST',
    body: JSON.stringify({ component_id: cid })
  });
  if (res.error) { alert(res.error); return; }
  addedIds.add(cid);
  // Reload page to show the new card properly
  window.location.reload();
}

// ── Remove component ──────────────────────────────────
async function removeComponent(cid) {
  if (!confirm('Remove this component from the dashboard?')) return;
  await apiFetch(`/api/project/${PROJECT_ID}/components/${cid}`, { method: 'DELETE' });
  const card = document.getElementById(`card-${cid}`);
  if (card) { card.style.opacity = '0'; card.style.transform = 'scale(0.9)';
              setTimeout(() => card.remove(), 300); }
  addedIds.delete(cid);
  updateStats();
}

// ── Rename ────────────────────────────────────────────
function startRename(cid) {
  document.getElementById(`rename-${cid}`).style.display = 'flex';
  document.getElementById(`rname-${cid}`).focus();
  toggleMenu(cid);
}
function cancelRename(cid) {
  document.getElementById(`rename-${cid}`).style.display = 'none';
}
async function saveRename(cid) {
  const input = document.getElementById(`rname-${cid}`);
  const name  = input.value.trim();
  await apiFetch(`/api/project/${PROJECT_ID}/components/${cid}/rename`, {
    method: 'PUT',
    body: JSON.stringify({ name })
  });
  const nameEl = document.getElementById(`name-${cid}`);
  if (nameEl) nameEl.textContent = name || cid;
  cancelRename(cid);
}

// ── Dropdown ──────────────────────────────────────────
function toggleMenu(cid) {
  const menu = document.getElementById(`menu-${cid}`);
  const wasOpen = menu.classList.contains('open');
  document.querySelectorAll('.dropdown.open').forEach(d => d.classList.remove('open'));
  if (!wasOpen) menu.classList.add('open');
}

// ── History Chart ─────────────────────────────────────
async function openHistory(cid, label) {
  document.getElementById('history-modal').style.display = 'flex';
  document.getElementById('history-title').textContent = `History — ${label}`;

  const data = await apiFetch(`/api/history/${PROJECT_ID}/${cid}?limit=60`);
  const labels = data.map(d => d.t.slice(11, 19));
  const values = data.map(d => parseFloat(d.value) || 0);

  const ctx = document.getElementById('history-chart').getContext('2d');
  if (historyChart) historyChart.destroy();
  historyChart = new Chart(ctx, {
    type: 'line',
    data: {
      labels,
      datasets: [{
        label,
        data: values,
        borderColor: '#6366f1',
        backgroundColor: 'rgba(99,102,241,0.08)',
        borderWidth: 2,
        pointRadius: 3,
        pointBackgroundColor: '#6366f1',
        tension: 0.4,
        fill: true
      }]
    },
    options: {
      responsive: true,
      plugins: { legend: { display: false } },
      scales: {
        x: { ticks: { color: '#8a8fa8', font: { size: 11 } },
             grid: { color: '#2e3248' } },
        y: { ticks: { color: '#8a8fa8', font: { size: 11 } },
             grid: { color: '#2e3248' } }
      }
    }
  });
}

// ── Stats update ──────────────────────────────────────
function updateStats() {
  const cards = document.querySelectorAll('.comp-card');
  let sensors = 0, actuators = 0;
  cards.forEach(c => {
    if (c.querySelector('.badge-sensor'))   sensors++;
    if (c.querySelector('.badge-actuator')) actuators++;
  });
  document.getElementById('stat-count').textContent     = cards.length;
  document.getElementById('stat-sensors').textContent   = sensors;
  document.getElementById('stat-actuators').textContent = actuators;
}

// ── Drag and Drop ─────────────────────────────────────
let draggedCard = null;

function initDragAndDrop() {
  const grid = document.getElementById('components-grid');
  if (!grid) return;
  
  grid.addEventListener('dragstart', handleDragStart);
  grid.addEventListener('dragend', handleDragEnd);
  grid.addEventListener('dragover', handleDragOver);
  grid.addEventListener('dragenter', handleDragEnter);
  grid.addEventListener('dragleave', handleDragLeave);
  grid.addEventListener('drop', handleDrop);
  
  // Add draggable attribute to cards
  document.querySelectorAll('.comp-card').forEach(card => {
    card.setAttribute('draggable', 'true');
    card.classList.add('draggable');
  });
}

function handleDragStart(e) {
  draggedCard = e.target.closest('.comp-card');
  if (!draggedCard) return;
  
  draggedCard.classList.add('dragging');
  e.dataTransfer.effectAllowed = 'move';
  e.dataTransfer.setData('text/plain', draggedCard.dataset.id);
}

function handleDragEnd(e) {
  if (draggedCard) {
    draggedCard.classList.remove('dragging');
    draggedCard = null;
  }
  
  // Remove drag-over styling from all cards
  document.querySelectorAll('.comp-card').forEach(card => {
    card.classList.remove('drag-over');
  });
  
  // Save the new order
  saveComponentOrder();
}

function handleDragOver(e) {
  e.preventDefault();
  e.dataTransfer.dropEffect = 'move';
}

function handleDragEnter(e) {
  e.preventDefault();
  const card = e.target.closest('.comp-card');
  if (card && card !== draggedCard) {
    card.classList.add('drag-over');
  }
}

function handleDragLeave(e) {
  const card = e.target.closest('.comp-card');
  if (card) {
    card.classList.remove('drag-over');
  }
}

function handleDrop(e) {
  e.preventDefault();
  const targetCard = e.target.closest('.comp-card');
  if (!targetCard || !draggedCard || targetCard === draggedCard) return;
  
  const grid = document.getElementById('components-grid');
  const cards = [...grid.querySelectorAll('.comp-card')];
  const draggedIndex = cards.indexOf(draggedCard);
  const targetIndex = cards.indexOf(targetCard);
  
  if (draggedIndex < targetIndex) {
    targetCard.parentNode.insertBefore(draggedCard, targetCard.nextSibling);
  } else {
    targetCard.parentNode.insertBefore(draggedCard, targetCard);
  }
}

async function saveComponentOrder() {
  const grid = document.getElementById('components-grid');
  if (!grid) return;
  
  const cards = [...grid.querySelectorAll('.comp-card')];
  const componentIds = cards.map(card => card.dataset.id).filter(id => id);
  
  if (componentIds.length === 0) return;
  
  try {
    await fetch(`/api/project/${PROJECT_ID}/components/reorder`, {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({ component_ids: componentIds })
    });
  } catch (e) {
    console.error('Failed to save component order:', e);
  }
}
