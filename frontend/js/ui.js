// ui.js — pure rendering, no API calls

const STAGES = ['queued','downloading','transcribing','extracting','indexing','summarizing','ready'];

// ── Toast ─────────────────────────────────────────────────────────────────────
let _toastStack = null;

function getToastStack() {
  if (!_toastStack) {
    _toastStack = document.createElement('div');
    _toastStack.className = 'toast-stack';
    document.body.appendChild(_toastStack);
  }
  return _toastStack;
}

export function toast(msg, type = 'info', duration = 4000) {
  const el = document.createElement('div');
  el.className = `toast${type === 'error' ? ' error' : type === 'success' ? ' success' : ''}`;
  el.textContent = msg;
  getToastStack().appendChild(el);
  setTimeout(() => el.remove(), duration);
}

// ── Progress ──────────────────────────────────────────────────────────────────
export function updateProgress(wrap, status) {
  wrap.classList.add('visible');
  const fill = wrap.querySelector('.progress-bar-fill');
  const stageLbl = wrap.querySelector('.progress-stage');
  const msgLbl   = wrap.querySelector('.progress-msg');

  fill.style.width = `${Math.round(status.progress * 100)}%`;
  stageLbl.textContent = status.stage.toUpperCase();
  msgLbl.textContent = status.message;

  // Update step indicators
  const steps = wrap.querySelectorAll('.stage-step');
  steps.forEach(s => {
    const sStage = s.dataset.stage;
    const sIdx   = STAGES.indexOf(sStage);
    const curIdx = STAGES.indexOf(status.stage);
    s.classList.remove('active', 'done');
    if (sStage === status.stage) s.classList.add('active');
    else if (sIdx < curIdx)      s.classList.add('done');
  });
}

export function hideProgress(wrap) {
  wrap.classList.remove('visible');
}

// ── Summary ───────────────────────────────────────────────────────────────────
export function renderSummary(container, summary, onTimestampClick) {
  const dur = summary.duration_sec;
  const mm  = Math.floor(dur / 60);
  const ss  = Math.floor(dur % 60);

  container.innerHTML = `
    <div class="summary-meta">
      <span>📄 ${escHtml(summary.title)}</span>
      <span>⏱ ${mm}m ${ss}s</span>
      <span>${summary.sections.length} sections</span>
    </div>
    <div class="summary-sections">
      ${summary.sections.map(sec => `
        <div class="summary-section">
          <div class="summary-section-header">
            <h3>${escHtml(sec.heading)}</h3>
            <span class="summary-ts" data-ts="${sec.timestamp_sec}">${fmtTs(sec.timestamp_sec)}</span>
          </div>
          <p>${escHtml(sec.content)}</p>
        </div>
      `).join('')}
    </div>
  `;

  container.querySelectorAll('.summary-ts').forEach(el => {
    el.addEventListener('click', () => onTimestampClick(parseFloat(el.dataset.ts)));
  });
}

// ── Q&A answer ────────────────────────────────────────────────────────────────
export function renderAnswer(container, question, resp, jobId, onCitationClick) {
  const NOT_FOUND = "The lecture does not appear to cover this topic";
  const isNotFound = resp.answer.startsWith(NOT_FOUND);

  const item = document.createElement('div');
  item.className = 'qa-item card';
  item.style.padding = '1rem';
  item.innerHTML = `
    <div class="qa-question">${escHtml(question)}</div>
    <div class="qa-answer${isNotFound ? ' not-found' : ''}">${escHtml(resp.answer)}</div>
    <div class="qa-footer">
      <span class="badge badge-${resp.confidence}">${resp.confidence} confidence</span>
    </div>
    ${resp.citations.length ? `
      <div class="qa-citations" style="margin-top:.6rem;">
        <div class="citations-label">Sources</div>
        <div class="citation-chips">
          ${resp.citations.map(c => `
            <span class="citation-chip" data-ts="${c.start_ts}" data-keyframe="${c.keyframe_path ?? ''}">
              <span class="ts">${fmtTs(c.start_ts)}</span>
              <span>${(c.retrieval_score * 100).toFixed(0)}%</span>
            </span>
          `).join('')}
        </div>
      </div>
    ` : ''}
  `;

  // Citation click
  item.querySelectorAll('.citation-chip').forEach(chip => {
    chip.addEventListener('click', () => {
      onCitationClick(parseFloat(chip.dataset.ts), chip.dataset.keyframe, jobId);
    });
  });

  container.prepend(item);
}

// ── Keyframe modal ────────────────────────────────────────────────────────────
export function openKeyframeModal(modal, imgSrc, ts) {
  modal.querySelector('img').src = imgSrc;
  modal.querySelector('.modal-caption').textContent = `Keyframe at ${fmtTs(ts)}`;
  modal.classList.add('open');
}

export function closeModal(modal) {
  modal.classList.remove('open');
  modal.querySelector('img').src = '';
}

// ── Empty state ───────────────────────────────────────────────────────────────
export function showEmpty(container, icon, msg) {
  container.innerHTML = `
    <div class="empty-state">
      <div class="empty-icon">${icon}</div>
      <p>${msg}</p>
    </div>
  `;
}

// ── Error state ───────────────────────────────────────────────────────────────
export function showError(container, msg) {
  container.innerHTML = `
    <div class="empty-state">
      <div class="empty-icon" style="color:var(--danger)">⚠</div>
      <p style="color:var(--danger)">${escHtml(msg)}</p>
    </div>
  `;
}

// ── Helpers ───────────────────────────────────────────────────────────────────
export function fmtTs(sec) {
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  return `${String(m).padStart(2,'0')}:${String(s).padStart(2,'0')}`;
}

function escHtml(str) {
  return String(str)
    .replace(/&/g,'&amp;')
    .replace(/</g,'&lt;')
    .replace(/>/g,'&gt;')
    .replace(/"/g,'&quot;')
    .replace(/'/g,'&#39;');
}
