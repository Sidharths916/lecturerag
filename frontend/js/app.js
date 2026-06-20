// app.js — application controller

import * as API  from './api.js';
import * as UI   from './ui.js';

// ── State ─────────────────────────────────────────────────────────────────────
let _jobId       = null;
let _pollTimer   = null;
let _activeTab   = 'url';

// ── DOM refs ──────────────────────────────────────────────────────────────────
const $ = id => document.getElementById(id);

const tabBtns       = document.querySelectorAll('.tab-btn');
const tabPanels     = document.querySelectorAll('.tab-panel');
const urlInput      = $('url-input');
const whisperSel    = $('whisper-model');
const submitUrlBtn  = $('submit-url-btn');
const dropZone      = $('drop-zone');
const fileInput     = $('file-input');
const browseLink    = $('browse-link');
const whisperSelFile= $('whisper-model-file');
const submitFileBtn = $('submit-file-btn');
const progressWrap  = $('progress-wrap');
const resultsArea   = $('results-area');
const summaryCard   = $('summary-card');
const summaryBody   = $('summary-body');
const qaInput       = $('qa-input');
const qaSubmitBtn   = $('qa-submit-btn');
const qaHistory     = $('qa-history');
const modal         = $('keyframe-modal');
const modalClose    = $('modal-close');
const resetBtn      = $('reset-btn');

// ── Tabs ──────────────────────────────────────────────────────────────────────
tabBtns.forEach(btn => {
  btn.addEventListener('click', () => {
    _activeTab = btn.dataset.tab;
    tabBtns.forEach(b => b.classList.toggle('active', b === btn));
    tabPanels.forEach(p => p.classList.toggle('active', p.id === `tab-${_activeTab}`));
  });
});

// ── Drop zone ─────────────────────────────────────────────────────────────────
let _selectedFile = null;

browseLink.addEventListener('click', () => fileInput.click());
dropZone.addEventListener('click', e => { if (e.target !== browseLink) fileInput.click(); });

dropZone.addEventListener('dragover', e => {
  e.preventDefault();
  dropZone.classList.add('drag-over');
});

dropZone.addEventListener('dragleave', () => dropZone.classList.remove('drag-over'));

dropZone.addEventListener('drop', e => {
  e.preventDefault();
  dropZone.classList.remove('drag-over');
  const f = e.dataTransfer.files[0];
  if (f) selectFile(f);
});

fileInput.addEventListener('change', () => {
  if (fileInput.files[0]) selectFile(fileInput.files[0]);
});

function selectFile(f) {
  _selectedFile = f;
  dropZone.querySelector('p').innerHTML =
    `<strong>${escHtmlSimple(f.name)}</strong> (${(f.size/1024/1024).toFixed(1)} MB)`;
  dropZone.querySelector('.file-types').textContent = 'Click to change';
  submitFileBtn.disabled = false;
}

// ── Submit URL ────────────────────────────────────────────────────────────────
submitUrlBtn.addEventListener('click', async () => {
  const url = urlInput.value.trim();
  if (!url) { UI.toast('Enter a YouTube URL', 'error'); return; }

  setSubmitting(true);
  try {
    const res = await API.submitUrl(url, whisperSel.value);
    startPolling(res.job_id);
  } catch (err) {
    UI.toast(err.message, 'error');
    setSubmitting(false);
  }
});

urlInput.addEventListener('keydown', e => { if (e.key === 'Enter') submitUrlBtn.click(); });

// ── Submit File ───────────────────────────────────────────────────────────────
submitFileBtn.addEventListener('click', async () => {
  if (!_selectedFile) { UI.toast('Select a video file first', 'error'); return; }

  setSubmitting(true);
  try {
    const res = await API.submitFile(_selectedFile, whisperSelFile.value);
    startPolling(res.job_id);
  } catch (err) {
    UI.toast(err.message, 'error');
    setSubmitting(false);
  }
});

// ── Polling ───────────────────────────────────────────────────────────────────
function startPolling(jobId) {
  _jobId = jobId;
  resultsArea.classList.remove('visible');
  progressWrap.classList.add('visible');

  _pollTimer = setInterval(async () => {
    try {
      const status = await API.getStatus(jobId);
      UI.updateProgress(progressWrap, status);

      if (status.stage === 'ready') {
        clearInterval(_pollTimer);
        await loadResults(jobId);
      } else if (status.stage === 'error') {
        clearInterval(_pollTimer);
        UI.hideProgress(progressWrap);
        UI.toast(`Processing failed: ${status.message}`, 'error');
        setSubmitting(false);
      }
    } catch (err) {
      clearInterval(_pollTimer);
      UI.toast(`Polling error: ${err.message}`, 'error');
      setSubmitting(false);
    }
  }, 1500);
}

// ── Load results ──────────────────────────────────────────────────────────────
async function loadResults(jobId) {
  try {
    const [meta, summary] = await Promise.all([
      API.getJobMeta(jobId),
      API.getSummary(jobId),
    ]);

    // Update results header
    $('results-title').textContent = meta.title ?? 'Untitled Lecture';
    if (meta.youtube_url) {
      const link = $('yt-link');
      link.href = meta.youtube_url;
      link.style.display = 'inline-flex';
    }

    // Render summary
    if (summary) {
      UI.renderSummary(summaryBody, summary, ts => {
        openYouTubeAtTs(meta.youtube_url, ts);
      });
    } else {
      UI.showEmpty(summaryBody, '📄', 'Summary not available.');
    }

    // Enable Q&A
    qaInput.disabled = false;
    qaSubmitBtn.disabled = false;
    UI.showEmpty(qaHistory, '💬', 'Ask a question about the lecture above.');

    // Show results, hide progress
    UI.hideProgress(progressWrap);
    resultsArea.classList.add('visible');
    setSubmitting(false);
    UI.toast('Ready!', 'success');
    resultsArea.scrollIntoView({ behavior: 'smooth', block: 'start' });

  } catch (err) {
    UI.hideProgress(progressWrap);
    UI.toast(`Failed to load results: ${err.message}`, 'error');
    setSubmitting(false);
  }
}

// ── Q&A ───────────────────────────────────────────────────────────────────────
qaSubmitBtn.addEventListener('click', submitQuestion);
qaInput.addEventListener('keydown', e => { if (e.key === 'Enter') submitQuestion(); });

async function submitQuestion() {
  const q = qaInput.value.trim();
  if (!q || !_jobId) return;

  qaSubmitBtn.disabled = true;
  qaInput.disabled = true;

  // Show spinner placeholder
  const placeholder = document.createElement('div');
  placeholder.className = 'qa-item card';
  placeholder.style.padding = '1rem';
  placeholder.innerHTML = `<div style="display:flex;align-items:center;gap:.5rem;color:var(--ink-3);font-size:.82rem;"><div class="spinner"></div> Searching lecture...</div>`;
  qaHistory.prepend(placeholder);

  try {
    const resp = await API.askQuestion(_jobId, q);
    placeholder.remove();
    UI.renderAnswer(qaHistory, q, resp, _jobId, onCitationClick);
    qaInput.value = '';
    // Remove empty state if present
    const empty = qaHistory.querySelector('.empty-state');
    if (empty) empty.remove();
  } catch (err) {
    placeholder.remove();
    UI.toast(`Q&A error: ${err.message}`, 'error');
  } finally {
    qaSubmitBtn.disabled = false;
    qaInput.disabled = false;
    qaInput.focus();
  }
}

// ── Citation / keyframe ───────────────────────────────────────────────────────
function onCitationClick(ts, keyframePath, jobId) {
  if (!keyframePath) {
    UI.toast('No keyframe for this timestamp', 'info');
    return;
  }
  const imgSrc = API.keyframeUrl(jobId, ts);
  UI.openKeyframeModal(modal, imgSrc, ts);
}

modalClose.addEventListener('click', () => UI.closeModal(modal));
modal.addEventListener('click', e => { if (e.target === modal) UI.closeModal(modal); });
document.addEventListener('keydown', e => { if (e.key === 'Escape') UI.closeModal(modal); });

// ── YouTube deep-link ─────────────────────────────────────────────────────────
function openYouTubeAtTs(ytUrl, ts) {
  if (!ytUrl) return;
  const url = new URL(ytUrl);
  url.searchParams.set('t', Math.floor(ts));
  window.open(url.toString(), '_blank', 'noopener');
}

// ── Reset ─────────────────────────────────────────────────────────────────────
resetBtn.addEventListener('click', () => {
  if (_pollTimer) clearInterval(_pollTimer);
  _jobId = null;
  _selectedFile = null;
  urlInput.value = '';
  fileInput.value = '';
  progressWrap.classList.remove('visible');
  resultsArea.classList.remove('visible');
  qaInput.disabled = true;
  qaSubmitBtn.disabled = true;
  qaHistory.innerHTML = '';
  summaryBody.innerHTML = '';
  setSubmitting(false);
  // Reset drop zone text
  dropZone.querySelector('p').innerHTML = `Drop a video here or <span class="browse-link" id="browse-link">browse</span>`;
  dropZone.querySelector('.file-types').textContent = 'MP4, MKV, MOV, AVI, WebM';
  submitFileBtn.disabled = true;
  $('yt-link').style.display = 'none';
});

// ── Helpers ───────────────────────────────────────────────────────────────────
function setSubmitting(active) {
  submitUrlBtn.disabled  = active;
  submitFileBtn.disabled = active || !_selectedFile;
  if (active) {
    submitUrlBtn.innerHTML  = '<div class="spinner"></div> Processing…';
    submitFileBtn.innerHTML = '<div class="spinner"></div> Processing…';
  } else {
    submitUrlBtn.innerHTML  = 'Analyze →';
    submitFileBtn.innerHTML = 'Analyze →';
  }
}

function escHtmlSimple(str) {
  return String(str).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
}
