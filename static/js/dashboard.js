// dashboard.js — case list rendering + new case generation.

let selectedDifficulty = 'easy';

document.querySelectorAll('.diff-chip').forEach((chip) => {
  chip.addEventListener('click', () => {
    document.querySelectorAll('.diff-chip').forEach((c) => c.classList.remove('active'));
    chip.classList.add('active');
    selectedDifficulty = chip.dataset.diff;
  });
});

document.getElementById('logoutBtn').addEventListener('click', async () => {
  await fetch('/api/logout', { method: 'POST' });
  window.location.href = '/login';
});

document.getElementById('newCaseBtn').addEventListener('click', async () => {
  const btn = document.getElementById('newCaseBtn');
  btn.disabled = true;
  const original = btn.textContent;
  btn.innerHTML = '<span class="spinner"></span>Generating case…';

  try {
    const resp = await fetch('/generate_case', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ difficulty: selectedDifficulty }),
    });
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.error || 'Could not generate case.');
    window.location.href = `/case/${data.case_id}`;
  } catch (err) {
    alert(err.message);
    btn.disabled = false;
    btn.textContent = original;
  }
});

function formatDate(iso) {
  try {
    const d = new Date(iso);
    return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
  } catch {
    return iso;
  }
}

function renderCases(cases) {
  const grid = document.getElementById('caseGrid');
  if (!cases.length) {
    grid.innerHTML = '<div class="empty-state">No cases yet. Generate your first mystery above 🕵️</div>';
    return;
  }

  grid.innerHTML = cases.map((c) => {
    const statusLabel = c.status === 'solved' ? 'Solved' : 'In Progress';
    const statusClass = c.status === 'solved' ? 'solved' : 'in_progress';
    return `
      <div class="case-card" data-id="${c.id}">
        <div class="case-card-left">
          <div class="case-title">${c.title}</div>
          <div class="case-meta">
            <span class="badge ${c.difficulty}">${c.difficulty}</span>
            <span class="badge ${statusClass}">${statusLabel}</span>
            <span>Attempts: ${c.attempts}</span>
            <span>Updated ${formatDate(c.updated_at)}</span>
          </div>
        </div>
        <button class="btn btn-sm">${c.status === 'solved' ? 'Review Case' : 'Continue'} &rarr;</button>
      </div>
    `;
  }).join('');

  grid.querySelectorAll('.case-card').forEach((card) => {
    card.addEventListener('click', () => {
      window.location.href = `/case/${card.dataset.id}`;
    });
  });
}

async function loadCases() {
  try {
    const resp = await fetch('/get_cases');
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.error || 'Could not load cases.');
    renderCases(data.cases);
  } catch (err) {
    document.getElementById('caseGrid').innerHTML =
      `<div class="empty-state">Error loading cases: ${err.message}</div>`;
  }
}

loadCases();
