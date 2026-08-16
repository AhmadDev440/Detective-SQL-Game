// game.js — the core gameplay loop: load case, run queries, submit culprit,
// autosave notes/progress.

const caseId = document.body.dataset.caseId;
let notesSaveTimer = null;
let currentStatus = 'in_progress';

document.getElementById('logoutBtn').addEventListener('click', async () => {
  await fetch('/api/logout', { method: 'POST' });
  window.location.href = '/login';
});

function escapeHtml(str) {
  const div = document.createElement('div');
  div.textContent = str;
  return div.textContent;
}

function renderSchema(schema) {
  const panel = document.getElementById('schemaPanel');
  panel.innerHTML = schema.map((t) => `
    <div class="schema-table">
      <div class="schema-table-name">${escapeHtml(t.name)}</div>
      <div class="schema-cols">
        ${t.columns.map((c) => `<span class="schema-col">${escapeHtml(c.name)} <em style="opacity:.6">${escapeHtml(c.type)}</em></span>`).join('')}
      </div>
    </div>
  `).join('');
}

function renderHistory(history) {
  const list = document.getElementById('historyList');
  if (!history.length) {
    list.innerHTML = '<div style="color:var(--text-dim);font-size:0.8rem">No queries yet.</div>';
    return;
  }
  list.innerHTML = history.slice().reverse().map((h) => `
    <div class="history-item ${h.was_error ? 'err' : ''}" title="Click to reuse">${escapeHtml(h.query)}</div>
  `).join('');
  list.querySelectorAll('.history-item').forEach((el, idx) => {
    const item = history.slice().reverse()[idx];
    el.addEventListener('click', () => {
      document.getElementById('sqlEditor').value = item.query;
    });
  });
}

function updateProgressUI(status, attempts) {
  currentStatus = status;
  const bar = document.getElementById('progressBar');
  const label = document.getElementById('progressLabel');
  if (status === 'solved') {
    bar.style.width = '100%';
    label.textContent = `Case solved after ${attempts} attempt(s). 🎉`;
  } else {
    const pct = Math.min(15 + attempts * 10, 85);
    bar.style.width = pct + '%';
    label.textContent = attempts > 0
      ? `${attempts} accusation(s) made — keep investigating.`
      : `Investigation in progress.`;
  }
}

async function loadCase() {
  try {
    const resp = await fetch(`/case/${caseId}/state`);
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.error || 'Could not load case.');

    const c = data.case;
    document.title = `SQL Detective — ${c.title}`;
    document.getElementById('caseBadgeRow').innerHTML =
      `${escapeHtml(c.title)} &nbsp; <span class="badge ${c.difficulty}">${c.difficulty}</span>`;
    document.getElementById('storyText').textContent = c.story;
    document.getElementById('notesArea').value = c.notes || '';
    renderSchema(c.schema);
    renderHistory(data.query_history);
    updateProgressUI(c.status, c.attempts);

    if (c.status === 'solved') {
      document.getElementById('submitCulpritBtn').disabled = true;
      document.getElementById('culpritInput').disabled = true;
    }
  } catch (err) {
    document.getElementById('storyText').textContent = 'Error loading case: ' + err.message;
  }
}

function renderResults(result) {
  const area = document.getElementById('resultsArea');
  if (!result.columns.length) {
    area.innerHTML = '<div style="color:var(--text-dim);font-size:0.85rem">Query ran successfully — no rows returned.</div>';
    return;
  }
  const head = result.columns.map((c) => `<th>${escapeHtml(c)}</th>`).join('');
  const rows = result.rows.map((r) => `<tr>${r.map((v) => `<td>${v === null ? '<em style="opacity:.5">NULL</em>' : escapeHtml(String(v))}</td>`).join('')}</tr>`).join('');
  area.innerHTML = `
    <div style="font-size:0.78rem;color:var(--text-dim);margin-bottom:8px">
      ${result.row_count} row(s)${result.truncated ? ' (truncated to 200)' : ''}
    </div>
    <div class="results-table-wrap">
      <table class="results-table"><thead><tr>${head}</tr></thead><tbody>${rows}</tbody></table>
    </div>
  `;
}

async function runQuery() {
  const editor = document.getElementById('sqlEditor');
  const query = editor.value.trim();
  const btn = document.getElementById('runQueryBtn');
  const area = document.getElementById('resultsArea');
  if (!query) return;

  btn.disabled = true;
  const original = btn.textContent;
  btn.innerHTML = '<span class="spinner"></span>Running…';

  try {
    const resp = await fetch('/run_query', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ case_id: Number(caseId), query }),
    });
    const data = await resp.json();
    if (!resp.ok || !data.ok) {
      area.innerHTML = `<div class="query-error">${escapeHtml(data.error || 'Query failed.')}</div>`;
    } else {
      renderResults(data.result);
    }
  } catch (err) {
    area.innerHTML = `<div class="query-error">${escapeHtml(err.message)}</div>`;
  } finally {
    btn.disabled = false;
    btn.textContent = original;
    refreshHistory();
  }
}

async function refreshHistory() {
  try {
    const resp = await fetch(`/case/${caseId}/state`);
    const data = await resp.json();
    if (resp.ok) renderHistory(data.query_history);
  } catch { /* non-critical */ }
}

document.getElementById('runQueryBtn').addEventListener('click', runQuery);
document.getElementById('sqlEditor').addEventListener('keydown', (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
    e.preventDefault();
    runQuery();
  }
});

// Autosave notes (debounced)
document.getElementById('notesArea').addEventListener('input', () => {
  const indicator = document.getElementById('saveIndicator');
  indicator.textContent = 'saving…';
  clearTimeout(notesSaveTimer);
  notesSaveTimer = setTimeout(async () => {
    try {
      await fetch('/save_progress', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          case_id: Number(caseId),
          notes: document.getElementById('notesArea').value,
        }),
      });
      indicator.textContent = 'saved ✓';
      setTimeout(() => { indicator.textContent = ''; }, 1500);
    } catch {
      indicator.textContent = 'save failed';
    }
  }, 700);
});

document.getElementById('submitCulpritBtn').addEventListener('click', async () => {
  const input = document.getElementById('culpritInput');
  const culprit = input.value.trim();
  const verdictBox = document.getElementById('verdictBox');
  if (!culprit) return;

  const btn = document.getElementById('submitCulpritBtn');
  btn.disabled = true;

  try {
    const resp = await fetch('/submit_culprit', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ case_id: Number(caseId), culprit }),
    });
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.error || 'Could not submit.');

    verdictBox.classList.remove('correct', 'wrong');
    verdictBox.classList.add('show', data.correct ? 'correct' : 'wrong');

    if (data.correct) {
      verdictBox.innerHTML = `
        <strong>Case closed! ${escapeHtml(culprit)} was the culprit.</strong>
        <p>${escapeHtml(data.explanation)}</p>
        <div style="margin-top:8px;font-family:var(--mono);font-size:0.8rem;opacity:0.85">
          ${data.sql_steps.map(escapeHtml).join('<br>')}
        </div>
      `;
      document.getElementById('submitCulpritBtn').disabled = true;
      input.disabled = true;
    } else {
      verdictBox.innerHTML = `<strong>Not quite.</strong> ${escapeHtml(culprit)} isn't who the evidence points to. Keep digging.`;
      btn.disabled = false;
    }

    updateProgressUI(data.correct ? 'solved' : 'in_progress', undefined);
    loadCase();
  } catch (err) {
    verdictBox.classList.remove('correct');
    verdictBox.classList.add('show', 'wrong');
    verdictBox.innerHTML = escapeHtml(err.message);
    btn.disabled = false;
  }
});

loadCase();
