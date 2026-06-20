// api.js — thin wrapper around the LectureRAG REST API

const BASE = '';  // same origin

export async function submitUrl(url, whisperModel = 'base') {
  const form = new FormData();
  form.append('url', url);
  form.append('whisper_model', whisperModel);
  const res = await fetch(`${BASE}/api/process`, { method: 'POST', body: form });
  if (!res.ok) throw new Error((await res.json()).detail ?? res.statusText);
  return res.json();   // { job_id, status }
}

export async function submitFile(file, whisperModel = 'base') {
  const form = new FormData();
  form.append('file', file);
  form.append('whisper_model', whisperModel);
  const res = await fetch(`${BASE}/api/process`, { method: 'POST', body: form });
  if (!res.ok) throw new Error((await res.json()).detail ?? res.statusText);
  return res.json();
}

export async function getStatus(jobId) {
  const res = await fetch(`${BASE}/api/status/${jobId}`);
  if (!res.ok) throw new Error(`Status check failed: ${res.status}`);
  return res.json();   // JobStatus
}

export async function getJobMeta(jobId) {
  const res = await fetch(`${BASE}/api/job/${jobId}/meta`);
  if (!res.ok) throw new Error(`Meta fetch failed: ${res.status}`);
  return res.json();
}

export async function getSummary(jobId) {
  const res = await fetch(`${BASE}/api/summary/${jobId}`);
  if (res.status === 202) return null;   // not ready yet
  if (!res.ok) throw new Error((await res.json()).detail ?? res.statusText);
  return res.json();   // StructuredSummary
}

export async function askQuestion(jobId, question) {
  const res = await fetch(`${BASE}/api/ask/${jobId}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ question }),
  });
  if (!res.ok) throw new Error((await res.json()).detail ?? res.statusText);
  return res.json();   // AskResponse
}

export function keyframeUrl(jobId, ts) {
  return `${BASE}/api/keyframe/${jobId}/${ts}`;
}
