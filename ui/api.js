/* HTTP client for the PACA API (v1, package customs-rag).
 *
 * Vanilla ES module, no build step. Every route is under /v1 and matches
 * docs/contract/ui-consumed-routes.json; scripts/check_contract.py asserts the
 * list against the OpenAPI schema.
 */

/** Base URL of the API: window.CUSTOMS_API_BASE, then ?api=, then localhost:8000. */
export const API_BASE = (
  (typeof window !== 'undefined' && window.CUSTOMS_API_BASE) ||
  (typeof location !== 'undefined' && new URLSearchParams(location.search).get('api')) ||
  'http://localhost:8000'
).replace(/\/+$/, '');

/** Error thrown for any non-2xx response. Mirrors {"error": {code, message, min_chars?, details?}}. */
export class ApiError extends Error {
  constructor(status, code, message, body) {
    super(message || `HTTP ${status}`);
    this.name = 'ApiError';
    this.status = status;
    this.code = code || 'unknown_error';
    this.body = body ?? null;
  }
}

function readError(status, body, fallbackText) {
  const error = body && typeof body === 'object' ? body.error : null;
  if (error && typeof error === 'object') {
    return new ApiError(status, error.code, error.message, body);
  }
  return new ApiError(status, 'http_error', fallbackText || `HTTP ${status}`, body);
}

/**
 * Fetch JSON from the API.
 *
 * @param {string} path route under /v1 (e.g. "/v1/snapshot")
 * @param {{method?: string, body?: any, headers?: Record<string,string>, signal?: AbortSignal}} [options]
 * @returns {Promise<any>} parsed JSON (or null for 204 / empty bodies)
 * @throws {ApiError} for non-2xx responses; TypeError for network failures
 */
export async function apiFetch(path, { method = 'GET', body, headers, signal } = {}) {
  const init = {
    method,
    signal,
    headers: { Accept: 'application/json', ...(headers || {}) },
  };
  if (body instanceof FormData) {
    // Let the browser set the multipart boundary.
    init.body = body;
  } else if (body !== undefined && body !== null) {
    init.headers['Content-Type'] = 'application/json';
    init.body = JSON.stringify(body);
  }

  const response = await fetch(`${API_BASE}${path}`, init);
  const text = await response.text();
  let parsed = null;
  if (text) {
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = null;
    }
  }
  if (!response.ok) {
    throw readError(response.status, parsed, text);
  }
  return parsed;
}

/* ---------------- Conversations ---------------- */

export async function createConversation() {
  return apiFetch('/v1/conversations', { method: 'POST' });
}

export async function listConversations(days = 7) {
  return apiFetch(`/v1/conversations?days=${encodeURIComponent(days)}`);
}

export async function getConversation(id) {
  return apiFetch(`/v1/conversations/${encodeURIComponent(id)}`);
}

export async function postMessage(id, query, idempotencyKey) {
  const body = { query };
  if (idempotencyKey) body.idempotency_key = idempotencyKey;
  return apiFetch(`/v1/conversations/${encodeURIComponent(id)}/messages`, {
    method: 'POST',
    body,
    headers: idempotencyKey ? { 'Idempotency-Key': idempotencyKey } : {},
  });
}

/* ---------------- Classification ---------------- */

export async function classify(query) {
  return apiFetch('/v1/classify', { method: 'POST', body: { query } });
}

/* ---------------- Corpus / ingestion ---------------- */

export async function getSnapshot() {
  return apiFetch('/v1/snapshot');
}

export async function postIngest(formData) {
  return apiFetch('/v1/ingest', { method: 'POST', body: formData });
}

export async function getIngestRun(runId) {
  return apiFetch(`/v1/ingest/${encodeURIComponent(runId)}`);
}

export async function listIngestRuns(limit = 20) {
  return apiFetch(`/v1/ingest?limit=${encodeURIComponent(limit)}`);
}

/* ---------------- Reviews ---------------- */

export async function postReview(requestId, payload) {
  return apiFetch(`/v1/reviews/${encodeURIComponent(requestId)}`, {
    method: 'POST',
    body: payload,
  });
}

/* ---------------- Health ---------------- */

export async function getHealth() {
  return apiFetch('/v1/health');
}

/* ---------------- Reranker (spec 027) ---------------- */

export async function getRerankStatus() {
  return apiFetch('/v1/rerank/status');
}
