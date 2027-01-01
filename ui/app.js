/* Customs Helper + Admin Panel: production ES module UI (no framework, no build step).
 *
 * Behaviour derived from the approved mockup (mockups/v2/app.js), wired to the
 * real HTTP API (ui/api.js). Spanish copy, accessible roles kept identical to
 * the mockup. Never invents tariff answers: every answer comes from the API.
 */

import {
  ApiError,
  createConversation,
  getConversation,
  getHealth,
  getIngestRun,
  getRerankStatus,
  getSnapshot,
  listConversations,
  listIngestRuns,
  postIngest,
  postMessage,
} from './api.js';
import {
  answerHeadline,
  collapseDescription,
  confidenceState,
  orderedCandidates,
} from './answer-view.js';
import { rerankIsBusy, rerankProgressPct, rerankStatusText } from './rerank-view.js';
import { prefsForSave, prefsFromStored } from './prefs.js';

/* ---------------- Constants ---------------- */

const PREFS_KEY = 'customsRagUi.v1';
const MIN_QUERY_CHARS = 10;
const DAY_MS = 24 * 60 * 60 * 1000;
const MAX_INGEST_POLLS = 120;
const POLL_INTERVAL_MS = 1000;
const STAGE_ORDER = ['extract', 'clean', 'normalize', 'validate', 'reconcile', 'chunk', 'embed', 'index'];

const CHEVRON =
  '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg>';

const DEFAULT_DISCLAIMER =
  'Sugerencia de apoyo a la revisión humana. No constituye una determinación legal ni una clasificación arancelaria vinculante.';
const DEFAULT_OUT_OF_SCOPE =
  'Solo se aceptan consultas de clasificación de mercancías. Describe el producto que quieres clasificar.';
const DEFAULT_GENERIC_ERROR =
  'No se pudo completar la consulta. Verifica que la API esté disponible e inténtalo de nuevo.';

const DEMO_QUERIES = {
  high: 'leche en polvo descremada para importar a México',
  mid: 'jugo de manzana sin fermentar en caja de 1 litro',
  low: 'repuesto metálico para máquina',
};

const CITATION_KIND = {
  tariff_node: 'Nodo arancelario',
  national_note: 'Nota nacional',
  nom_requirement: 'Requisito NOM',
  gir_rule: 'Regla GIR',
  uploaded_doc: 'Documento',
};

const RUN_STATUS = {
  completed: ['Completada', 'ok'],
  unchanged: ['Sin cambios', 'ok'],
  failed: ['Fallida', 'fail'],
  running: ['En curso', 'warn'],
  queued: ['En cola', 'warn'],
};

const RUN_MODE = {
  replace: 'Reemplazar snapshot',
  append: 'Añadir documentos',
};

const SHORT_MONTHS = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic'];

/* ---------------- State ---------------- */

const state = {
  conversations: [],
  activeId: null,
  thread: [],
  detail: null,
  pending: null,
  sending: false,
  costsVisible: true,
  demoChipsVisible: false,
  theme: 'light',
  snapshot: null,
  ingestRunning: false,
  files: [],
};

/* ---------------- Helpers ---------------- */

const INVISIBLE_RE = /[\u200b-\u200f\u2060\ufeff\u00ad]/g;
const WHITESPACE_RE = /\s+/g;

function normalizeQuery(text) {
  return String(text ?? '').replace(INVISIBLE_RE, '').replace(WHITESPACE_RE, ' ').trim();
}

function visibleLength(text) {
  return normalizeQuery(text).length;
}

function esc(value) {
  return String(value ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function fmtNum(value) {
  const n = Number(value);
  return Number.isFinite(n) ? n.toLocaleString('en-US') : '0';
}

function formatCost(value) {
  const n = Number(value);
  return '$' + (Number.isFinite(n) ? n : 0).toFixed(4);
}

function pad2(n) {
  return String(n).padStart(2, '0');
}

function formatChatName(iso) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '—';
  return (
    pad2(d.getDate()) + '/' + pad2(d.getMonth() + 1) + '/' + d.getFullYear() +
    ' ' + pad2(d.getHours()) + ':' + pad2(d.getMinutes())
  );
}

function formatRunDate(iso) {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '—';
  return `${d.getDate()} ${SHORT_MONTHS[d.getMonth()]} ${d.getFullYear()}, ${pad2(d.getHours())}:${pad2(d.getMinutes())}`;
}

function startOfDay(ms) {
  const d = new Date(ms);
  d.setHours(0, 0, 0, 0);
  return d.getTime();
}

function dayGroupLabel(iso, now) {
  const t = new Date(iso).getTime();
  if (Number.isNaN(t)) return 'Hoy';
  const diff = Math.round((startOfDay(now) - startOfDay(t)) / DAY_MS);
  if (diff <= 0) return 'Hoy';
  if (diff === 1) return 'Ayer';
  const d = new Date(t);
  return pad2(d.getDate()) + '/' + pad2(d.getMonth() + 1);
}

function consultCountFor(messageCount) {
  const messages = Number(messageCount) || 0;
  return messages > 0 ? Math.ceil(messages / 2) : 0;
}

function consultLabel(count) {
  return count === 0 ? 'Sin consultas' : count + (count === 1 ? ' consulta' : ' consultas');
}

function makeIdempotencyKey() {
  try {
    if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
      return crypto.randomUUID();
    }
  } catch { /* fall through */ }
  return 'idem-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 10);
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function formatDurationMs(ms) {
  const n = Number(ms);
  if (!Number.isFinite(n)) return '—';
  return (n / 1000).toFixed(1) + ' s';
}

/* ---------------- DOM handles ---------------- */

const dom = {};

function bindDom() {
  dom.root = document.documentElement;
  dom.thread = document.querySelector('[data-chat-thread]');
  dom.form = document.querySelector('[data-chat-form]');
  dom.input = document.querySelector('[data-chat-input]');
  dom.composerError = document.querySelector('[data-chat-error]');
  dom.newChatBtn = document.querySelector('[data-new-chat]');
  dom.sidebarList = document.querySelector('[data-chats-list]');
  dom.chatDate = document.querySelector('[data-chat-date]');
  dom.layout = document.querySelector('[data-helper-layout]');
  dom.costPane = document.querySelector('[data-cost-pane]');
  dom.themeBtn = document.querySelector('[data-theme-toggle]');
  dom.costsToggle = document.querySelector('[data-toggle-costs]');
  dom.demoChipsToggle = document.querySelector('[data-toggle-demo-chips]');
  dom.demoChips = document.querySelector('[data-demo-chips]');
  dom.apiPill = document.querySelector('[data-api-pill]');
  dom.datasetPill = document.querySelector('[data-dataset-pill]');

  dom.costCost = document.querySelector('[data-cost-cost]');
  dom.costTokensIn = document.querySelector('[data-cost-tokens-in]');
  dom.costTokensOut = document.querySelector('[data-cost-tokens-out]');
  dom.costTotalTokens = document.querySelector('[data-cost-total-tokens]');
  dom.costCalls = document.querySelector('[data-cost-calls]');

  dom.snapshotBody = document.querySelector('[data-snapshot-body]');
  dom.rerankBody = document.querySelector('[data-rerank-body]');
  dom.dropzone = document.querySelector('[data-dropzone]');
  dom.fileInput = document.querySelector('[data-file-input]');
  dom.browseBtn = document.querySelector('[data-browse-btn]');
  dom.fileList = document.querySelector('[data-file-list]');
  dom.ingestBtn = document.querySelector('[data-ingest-btn]');
  dom.ingestStatus = document.querySelector('[data-ingest-status]');
  dom.progress = document.querySelector('[data-progress]');
  dom.report = document.querySelector('[data-report]');
  dom.runsBody = document.querySelector('[data-runs-body]');
  dom.stageEls = Array.from(document.querySelectorAll('[data-stage]'));
}

/* ---------------- Preferences ---------------- */

function loadPrefs() {
  let stored = null;
  try {
    const raw = window.localStorage.getItem(PREFS_KEY);
    stored = raw ? JSON.parse(raw) : null;
  } catch { stored = null; }
  const prefs = prefsFromStored(stored);
  state.theme = prefs.theme;
  state.costsVisible = prefs.showCosts;
  state.demoChipsVisible = prefs.showDemoChips;
}

function savePrefs() {
  try {
    window.localStorage.setItem(PREFS_KEY, JSON.stringify(prefsForSave(state)));
  } catch { /* localStorage unavailable */ }
}

function applyTheme() {
  dom.root.setAttribute('data-theme', state.theme);
  if (!dom.themeBtn) return;
  const dark = state.theme === 'dark';
  dom.themeBtn.setAttribute('aria-pressed', dark ? 'true' : 'false');
  dom.themeBtn.innerHTML = dark
    ? '<span class="icon" aria-hidden="true">☀</span><span>Modo claro</span>'
    : '<span class="icon" aria-hidden="true">☾</span><span>Modo oscuro</span>';
}

function applyCostsPref() {
  const on = state.costsVisible !== false;
  if (dom.layout) dom.layout.classList.toggle('hide-costs', !on);
  if (dom.costPane) dom.costPane.hidden = !on;
  if (dom.costsToggle) dom.costsToggle.checked = on;
}

function applyDemoChipsPref() {
  const on = state.demoChipsVisible === true;
  if (dom.demoChips) dom.demoChips.hidden = !on;
  if (dom.demoChipsToggle) dom.demoChipsToggle.checked = on;
}

/* ---------------- API status pills ---------------- */

function markApiUp() {
  if (!dom.apiPill) return;
  dom.apiPill.classList.add('ok');
  dom.apiPill.classList.remove('is-down');
  dom.apiPill.textContent = 'API v1 en línea';
}

function markApiDown() {
  if (!dom.apiPill) return;
  dom.apiPill.classList.remove('ok');
  dom.apiPill.classList.add('is-down');
  dom.apiPill.textContent = 'API no disponible';
}

function setDatasetPill(version) {
  if (!dom.datasetPill) return;
  dom.datasetPill.textContent = version ? 'dataset ' + version : 'dataset sin snapshot';
}

async function checkHealth() {
  try {
    await getHealth();
    markApiUp();
  } catch {
    markApiDown();
  }
}

/* ---------------- Answer rendering (Design C «Pestañas») ---------------- */

function topicFor(answer) {
  if (!answer) return 'clasificación';
  const first = answer.result && Array.isArray(answer.result.path) && answer.result.path[0]
    ? answer.result.path[0].description
    : '';
  if (first) return String(first).split(';')[0].trim();
  if (answer.result && answer.result.description) return String(answer.result.description);
  if (answer.status === 'abstained') return 'sin resultado';
  if (answer.status === 'no_evidence') return 'sin evidencia';
  return 'clasificación';
}

function rateText(rate) {
  if (!rate) return '—';
  const kind = rate.kind || '';
  const text = rate.text != null && rate.text !== '' ? String(rate.text).trim() : '';
  switch (kind) {
    case 'exento':
      return 'Exento';
    case 'prohibida':
      return 'Prohibida';
    case 'ad_valorem': {
      if (text) return text.replace(/\s*%$/, '') + ' % ad valorem';
      if (rate.value != null) return rate.value + ' % ad valorem';
      return 'ad valorem';
    }
    case 'especifica':
      return text ? text + ' específico' : 'Específico';
    case 'compuesta':
      return text ? text + ' (compuesta)' : 'Compuesta';
    case 'desconocida':
      return text || 'Desconocida';
    default:
      return text || (rate.value != null ? String(rate.value) : '—');
  }
}

function vigenciaText(rates) {
  if (!rates) return '—';
  const from = rates.rate_effective_from;
  const to = rates.rate_effective_to;
  if (from && to) return `desde ${from} hasta ${to}`;
  if (from) return `desde ${from}`;
  if (to) return `hasta ${to}`;
  return '—';
}

function contributionsHtml(rates) {
  const rows = [
    ['IGI', rateText(rates ? rates.igi : null)],
    ['IGE', rateText(rates ? rates.ige : null)],
    ['Unidad', (rates && rates.unit) || '—'],
    ['Vigencia', vigenciaText(rates)],
  ];
  return (
    '<div class="c-rates">' +
    rows
      .map(([label, value]) => `<div class="c-rate"><span>${esc(label)}</span><strong>${esc(value)}</strong></div>`)
      .join('') +
    '</div>'
  );
}

function stepHtml(step) {
  const claim = esc(step && step.claim ? step.claim : '');
  const rules = step && step.rule_id ? esc(step.rule_id) : '';
  const cites = step && Array.isArray(step.citation_ids) ? step.citation_ids.map(esc).join(', ') : '';
  const suffix = [rules, cites].filter(Boolean).join(' · ');
  return `<li>${claim}${suffix ? ` <span class="step-cite">[${suffix}]</span>` : ''}</li>`;
}

function missingListHtml(list) {
  return (
    '<ul class="notice-list">' +
    list
      .map((item) => {
        const detail = esc((item && item.detail) || (item && item.kind) || 'Evidencia faltante');
        const kind = item && item.kind ? ` <em>(${esc(item.kind)})</em>` : '';
        return `<li>${detail}${kind}</li>`;
      })
      .join('') +
    '</ul>'
  );
}

function resumenHtml(answer, result) {
  const just = answer.justification || null;
  const summary = (just && just.summary) || 'Sin justificación registrada.';
  const steps = just && Array.isArray(just.steps) ? just.steps : [];
  const stepsHtml = steps.length ? `<ol class="steps">${steps.map(stepHtml).join('')}</ol>` : '';
  const missing = Array.isArray(answer.missing_evidence) ? answer.missing_evidence : [];
  const missingHtml =
    answer.status === 'answered' && missing.length
      ? `<h5>Evidencia faltante</h5>${missingListHtml(missing)}`
      : '';
  return (
    `<h5>Justificación</h5><p class="c-summary">${esc(summary)}</p>${stepsHtml}` +
    `<h5>Contribuciones</h5>${contributionsHtml(result ? result.rates : null)}` +
    missingHtml
  );
}

function pathHtml(path) {
  if (!path.length) return '<p class="c-summary">Sin ruta arancelaria disponible.</p>';
  const items = path
    .map(
      (step) =>
        `<li><span class="path-code">${esc(step.code || '')}</span><span class="path-desc">${esc(step.description || '')}</span></li>`,
    )
    .join('');
  return `<ol class="path" aria-label="Ruta arancelaria">${items}</ol>`;
}

function candidatesHtml(candidates) {
  if (!candidates.length) return '<p class="c-summary">Sin candidatos registrados.</p>';
  const ordered = orderedCandidates({ candidates });
  const items = ordered
    .map((cand) => {
      const code = cand.formatted_code || cand.code || '—';
      const rawScore = Number(cand.score);
      const pct = Number.isFinite(rawScore) ? Math.max(0, Math.min(100, Math.round(rawScore * 100))) : 0;
      const meta = [];
      if (cand.rerank_score != null && Number.isFinite(Number(cand.rerank_score))) {
        meta.push('Rerank: ' + Number(cand.rerank_score).toFixed(2));
      }
      if (cand.rank != null) meta.push('Rank ' + cand.rank);
      return (
        '<div class="cand-item">' +
        '<div class="cand cand-scored">' +
        `<code>${esc(code)}</code>` +
        `<span class="cand-score"><span class="score-label">Score:</span> <strong>${pct}%</strong></span>` +
        '</div>' +
        (meta.length ? `<p class="cand-meta">${esc(meta.join(' · '))}</p>` : '') +
        (cand.reason ? `<p class="cand-reason">${esc(cand.reason)}</p>` : '') +
        '</div>'
      );
    })
    .join('');
  return `<div class="cand-list">${items}</div>`;
}

function citationsHtml(answer) {
  const list = Array.isArray(answer.citations) ? answer.citations : [];
  let html = '<ul class="citations-list">';
  if (!list.length) {
    html += '<li class="cite-empty">Sin citaciones registradas.</li>';
  } else {
    for (const citation of list) {
      const kindLabel = CITATION_KIND[citation.kind] || citation.kind || '';
      const meta = [];
      if (kindLabel) meta.push(kindLabel);
      if (citation.source_title) meta.push(citation.source_title);
      else if (citation.source_authority) meta.push(citation.source_authority);
      if (citation.page != null) meta.push('p. ' + citation.page);
      if (citation.section) meta.push(citation.section);
      const prefix = citation.citation_id ? `[${citation.citation_id}] ` : '';
      const label = citation.label || citation.code || citation.chunk_id || 'Evidencia';
      html +=
        `<li><span class="cite-label">${esc(prefix + label)}</span>` +
        (meta.length ? `<span class="cite-meta">${esc(meta.join(' · '))}</span>` : '') +
        '</li>';
    }
  }
  html += '</ul>';
  const reqs = answer.related_requirements || {};
  const noms = Array.isArray(reqs.noms) ? reqs.noms : [];
  if (noms.length) {
    const text = noms
      .map((n) =>
        [
          n.nom,
          n.numeral != null ? `numeral ${n.numeral}` : null,
          n.annex_page != null ? `p. ${n.annex_page}` : null,
        ]
          .filter(Boolean)
          .join(' · '),
      )
      .join(' · ');
    html += `<div class="nom-line"><strong>NOM:</strong> ${esc(text)}</div>`;
  }
  const gir = Array.isArray(reqs.gir_rules) ? reqs.gir_rules : [];
  if (gir.length) {
    const text = gir.map((g) => g.label || g.rule_id).filter(Boolean).join(' · ');
    if (text) html += `<div class="nom-line"><strong>GIR:</strong> ${esc(text)}</div>`;
  }
  return html;
}

function warningCalloutHtml(answer, cs) {
  if (answer.status === 'abstained' || cs.insufficient) return '';
  const rationale = (answer.confidence && answer.confidence.rationale) || '';
  if (cs.band === 'low') {
    return (
      '<div class="confidence-callout conf-low" role="alert">' +
      '<span class="warn-icon blink" aria-hidden="true">⚠</span>' +
      `<span><strong>Confianza baja.</strong> ${esc(rationale || 'Revisa la evidencia antes de usar este resultado.')}</span>` +
      '</div>'
    );
  }
  if (cs.band === 'mid') {
    return (
      '<div class="confidence-callout conf-mid" role="status">' +
      '<span aria-hidden="true">ⓘ</span>' +
      `<span><strong>Confianza media.</strong> ${esc(rationale || 'Falta información para confirmar la fracción; revisa la evidencia.')}</span>` +
      '</div>'
    );
  }
  return '';
}

function abstainedNoteHtml(answer) {
  const missing = Array.isArray(answer.missing_evidence) ? answer.missing_evidence : [];
  return (
    '<div class="answer-abstained-note" role="alert">' +
    '<strong>Abstención.</strong> No se alcanzó el umbral de confianza para sugerir una fracción arancelaria.' +
    (missing.length ? missingListHtml(missing) : '') +
    '</div>'
  );
}

function answerCardHtml(answer, message, cs) {
  const status = answer.status || (message && message.classification_status) || 'answered';
  const abstained = status === 'abstained' || (answer.confidence && answer.confidence.band === 'insufficient');
  const result = answer.result || null;
  const candidates = Array.isArray(answer.candidates) ? answer.candidates : [];
  const path = result && Array.isArray(result.path) ? result.path : [];
  const citations = Array.isArray(answer.citations) ? answer.citations : [];
  const headline = answerHeadline(answer);
  const code = headline.code;
  const desc = headline.desc;
  const pctText = cs.pct == null ? '—' : cs.pct + '%';
  const warn =
    cs.band === 'low'
      ? '<span class="warn-icon blink" aria-label="Advertencia: confianza baja">⚠</span>'
      : '';
  const confAria =
    cs.pct == null ? 'Confianza desconocida' : `Confianza ${cs.pct} por ciento, banda ${cs.label}`;
  const confPill =
    `<div class="confidence conf-${cs.band}" role="status" aria-label="${esc(confAria)}">` +
    `<span class="conf-value">${pctText}</span>` +
    `<span class="conf-label">confianza ${esc(cs.label)}</span>${warn}</div>`;
  const callout = abstained ? abstainedNoteHtml(answer) : warningCalloutHtml(answer, cs);
  const tabs =
    '<div class="c-tabs" role="tablist" aria-label="Detalle del resultado">' +
    '<button class="c-tab is-active" type="button" role="tab" data-ctab="resumen" aria-selected="true">Resumen</button>' +
    `<button class="c-tab" type="button" role="tab" data-ctab="ruta" aria-selected="false">Ruta (${path.length})</button>` +
    `<button class="c-tab" type="button" role="tab" data-ctab="candidatos" aria-selected="false">Candidatos (${candidates.length})</button>` +
    '</div>';
  const panelResumen = `<div class="c-panel" data-cpanel="resumen" role="tabpanel">${resumenHtml(answer, result)}</div>`;
  const panelRuta = `<div class="c-panel" data-cpanel="ruta" role="tabpanel" hidden>${pathHtml(path)}</div>`;
  const panelCandidatos = `<div class="c-panel" data-cpanel="candidatos" role="tabpanel" hidden>${candidatesHtml(candidates)}</div>`;
  const cites =
    `<details class="c-cites"><summary>Citaciones (${citations.length})</summary>${citationsHtml(answer)}</details>`;
  const disclaimer = (answer.review && answer.review.disclaimer) || DEFAULT_DISCLAIMER;
  const foot = `<div class="answer-foot"><div class="disclaimer">${esc(disclaimer)}</div></div>`;
  const head =
    '<div class="answer-head">' +
    `<div class="result-code">${headline.tag ? `<span class="result-tag">${esc(headline.tag)}</span>` : ''}<span class="code">${esc(code)}</span><span class="desc">${esc(desc)}</span></div>` +
    confPill +
    '</div>';
  return (
    `<div class="answer style-c${abstained ? ' is-abstained' : ''}" data-band="${cs.band}" data-style="c" data-status="${esc(status)}">` +
    head +
    callout +
    tabs +
    panelResumen +
    panelRuta +
    panelCandidatos +
    cites +
    foot +
    '</div>'
  );
}

function metaLine(answer) {
  const parts = ['Customs Helper'];
  const gen = answer.generation || null;
  if (gen && gen.model) parts.push(String(gen.model));
  const latencyMs = answer.trace && typeof answer.trace.latency_ms === 'number' ? answer.trace.latency_ms : null;
  if (latencyMs != null && latencyMs > 0) parts.push((latencyMs / 1000).toFixed(1) + ' s');
  if (gen && (gen.tokens_in || gen.tokens_out)) {
    parts.push(`${fmtNum(gen.tokens_in)} tok in / ${fmtNum(gen.tokens_out)} out`);
  }
  if (gen && typeof gen.cost_usd === 'number') parts.push(formatCost(gen.cost_usd));
  return parts.length > 1 ? parts.join(' · ') : '';
}

function noEvidenceNode(answer) {
  const node = document.createElement('div');
  node.className = 'inline-notice is-warning';
  const missing = answer && Array.isArray(answer.missing_evidence) ? answer.missing_evidence : [];
  node.innerHTML =
    '<strong>Sin evidencia suficiente.</strong> No se encontró evidencia en el corpus para esta consulta. ' +
    'Reformula la descripción con más detalle (material, uso, presentación) e inténtalo de nuevo.' +
    (missing.length ? missingListHtml(missing) : '');
  return node;
}

function userBubble(text) {
  const article = document.createElement('article');
  article.className = 'msg user';
  const bubble = document.createElement('div');
  bubble.className = 'bubble';
  bubble.textContent = text || '';
  article.appendChild(bubble);
  return article;
}

function assistantNode(message, answer) {
  const article = document.createElement('article');
  article.className = 'msg assistant';
  const status = (answer && answer.status) || (message && message.classification_status) || 'answered';
  const cs = confidenceState(answer, message);
  article.setAttribute('data-status', status);
  article.setAttribute('data-band', cs.band);
  if (cs.pct != null) article.setAttribute('data-score', String(cs.pct));
  if (!answer) {
    const notice = document.createElement('div');
    notice.className = 'inline-notice';
    notice.textContent = 'Sin respuesta registrada para esta consulta.';
    article.appendChild(notice);
    return article;
  }
  const meta = metaLine(answer);
  if (meta) {
    const metaEl = document.createElement('div');
    metaEl.className = 'msg-meta';
    metaEl.textContent = meta;
    article.appendChild(metaEl);
  }
  if (status === 'no_evidence') {
    article.appendChild(noEvidenceNode(answer));
    return article;
  }
  const wrapper = document.createElement('div');
  wrapper.innerHTML = answerCardHtml(answer, message, cs);
  if (wrapper.firstElementChild) article.appendChild(wrapper.firstElementChild);
  return article;
}

function buildExchanges(messages) {
  const exchanges = [];
  for (const message of messages) {
    if (!message) continue;
    if (message.role === 'user') {
      exchanges.push({ user: message, assistant: null });
    } else if (message.role === 'assistant') {
      const last = exchanges[exchanges.length - 1];
      if (last && !last.assistant) last.assistant = message;
      else exchanges.push({ user: null, assistant: message });
    }
  }
  return exchanges;
}

function collapsedExchange(ex) {
  const answer = ex.assistant ? ex.assistant.answer_json || null : null;
  const query = (ex.user && ex.user.query_text) || (answer && answer.query && answer.query.text) || '';
  const cs = confidenceState(answer, ex.assistant);
  const titleLabel = 'Clasificación · ' + topicFor(answer);
  const desc = collapseDescription(answer);
  const pctText = cs.pct == null ? 'sin confianza' : `${cs.pct}%`;

  const details = document.createElement('details');
  details.className = 'exchange prev-exchange';
  details.setAttribute('data-band', cs.band);

  const summary = document.createElement('summary');
  summary.className = 'prev-summary';
  summary.setAttribute('aria-label', `${titleLabel}: ${query}. Confianza: ${pctText}. ${desc}`);
  const chip =
    cs.pct == null
      ? '<span class="conf-chip">Sin confianza</span>'
      : `<span class="conf-chip conf-${cs.band}">Confianza: ${cs.pct}%</span>`;
  summary.innerHTML =
    chip +
    `<span class="prev-title">${esc(titleLabel)}: ${esc(query)}</span>` +
    `<span class="prev-desc">${esc(desc)}</span>` +
    `<span class="prev-caret" aria-hidden="true">${CHEVRON}</span>`;

  const body = document.createElement('div');
  body.className = 'prev-body';
  if (ex.user) body.appendChild(userBubble(query));
  body.appendChild(assistantNode(ex.assistant, answer));
  details.appendChild(summary);
  details.appendChild(body);
  return details;
}

function expandedExchange(ex) {
  const section = document.createElement('section');
  section.className = 'exchange';
  const answer = ex.assistant ? ex.assistant.answer_json || null : null;
  const query = (ex.user && ex.user.query_text) || (answer && answer.query && answer.query.text) || '';
  if (ex.user) section.appendChild(userBubble(query));
  section.appendChild(assistantNode(ex.assistant, answer));
  return section;
}

function pendingExchange(query) {
  const section = document.createElement('section');
  section.className = 'exchange';
  section.appendChild(userBubble(query));
  const article = document.createElement('article');
  article.className = 'msg assistant';
  article.innerHTML =
    '<div class="answer style-c is-loading" role="status" aria-live="polite">' +
    '<span class="loading-dots" aria-hidden="true"><i></i><i></i><i></i></span>' +
    '<span>Consultando la API y preparando la evidencia…</span>' +
    '</div>';
  section.appendChild(article);
  return section;
}

/* ---------------- Costs panel ---------------- */

function updateCosts() {
  let tokensIn = 0;
  let tokensOut = 0;
  let cost = 0;
  let consults = 0;
  for (const message of state.thread) {
    if (!message) continue;
    if (message.role === 'user') consults += 1;
    const gen = message.answer_json && message.answer_json.generation;
    if (gen) {
      tokensIn += Number(gen.tokens_in) || 0;
      tokensOut += Number(gen.tokens_out) || 0;
      cost += Number(gen.cost_usd) || 0;
    }
  }
  if (dom.costCost) dom.costCost.textContent = formatCost(cost);
  if (dom.costTokensIn) dom.costTokensIn.textContent = fmtNum(tokensIn);
  if (dom.costTokensOut) dom.costTokensOut.textContent = fmtNum(tokensOut);
  if (dom.costTotalTokens) dom.costTotalTokens.textContent = fmtNum(tokensIn + tokensOut);
  if (dom.costCalls) dom.costCalls.textContent = String(consults);
}

/* ---------------- Composer inline messages ---------------- */

function hideComposerError() {
  if (!dom.composerError) return;
  dom.composerError.hidden = true;
  dom.composerError.textContent = '';
  dom.composerError.className = 'inline-error';
}

function showComposerError(text) {
  if (!dom.composerError) return;
  dom.composerError.className = 'inline-error';
  dom.composerError.textContent = text;
  dom.composerError.hidden = false;
}

function showComposerNotice(text, kind) {
  if (!dom.composerError) return;
  dom.composerError.className = 'inline-notice ' + (kind || '');
  dom.composerError.textContent = text;
  dom.composerError.hidden = false;
}

/* ---------------- Sidebar + chat ---------------- */

function renderSidebar() {
  if (!dom.sidebarList) return;
  dom.sidebarList.innerHTML = '';
  const list = state.conversations
    .slice()
    .sort((a, b) => new Date(b.created_at || 0).getTime() - new Date(a.created_at || 0).getTime());
  if (!list.length) {
    const empty = document.createElement('p');
    empty.className = 'chats-empty';
    empty.textContent = 'Sin chats en los últimos 7 días.';
    dom.sidebarList.appendChild(empty);
    return;
  }
  const now = Date.now();
  let currentLabel = null;
  for (const conversation of list) {
    const createdAt = conversation.created_at || new Date().toISOString();
    const label = dayGroupLabel(createdAt, now);
    if (label !== currentLabel) {
      currentLabel = label;
      const group = document.createElement('div');
      group.className = 'chat-group';
      group.textContent = label;
      dom.sidebarList.appendChild(group);
    }
    const button = document.createElement('button');
    button.type = 'button';
    const isActive = conversation.id === state.activeId;
    button.className = 'chat-item' + (isActive ? ' is-active' : '');
    button.setAttribute('data-chat-id', conversation.id);
    button.setAttribute('aria-current', isActive ? 'true' : 'false');
    const name = conversation.name || formatChatName(createdAt);
    const consults = consultCountFor(conversation.message_count);
    button.innerHTML =
      `<span class="chat-name">${esc(name)}</span>` +
      `<span class="chat-meta">${esc(consultLabel(consults))}</span>`;
    dom.sidebarList.appendChild(button);
  }
}

function setChatDate(detail) {
  if (!dom.chatDate) return;
  if (!detail) {
    dom.chatDate.textContent = '—';
    return;
  }
  dom.chatDate.textContent = detail.name || formatChatName(detail.created_at);
}

function renderChat() {
  if (!dom.thread) return;
  dom.thread.innerHTML = '';
  const exchanges = buildExchanges(state.thread);
  const pending = state.pending;
  if (!exchanges.length && !pending) {
    const empty = document.createElement('div');
    empty.className = 'chat-empty';
    empty.innerHTML =
      '<img class="chat-empty-logo" src="./paca-logo.svg" alt="PACA — Product Analysis &amp; Classification Agent" width="220" height="142">' +
      'Nueva conversación. Describe la mercancía que quieres clasificar para comenzar.' +
      '<span class="chat-empty-hint">Cada resultado es una sugerencia para revisión humana, nunca una determinación legal.</span>';
    dom.thread.appendChild(empty);
    updateCosts();
    return;
  }
  exchanges.forEach((ex, index) => {
    const isNewest = !pending && index === exchanges.length - 1;
    dom.thread.appendChild(isNewest ? expandedExchange(ex) : collapsedExchange(ex));
  });
  if (pending) dom.thread.appendChild(pendingExchange(pending.query));
  updateCosts();
  dom.thread.scrollTop = dom.thread.scrollHeight;
}

async function refreshConversations() {
  try {
    const data = await listConversations(7);
    const list = data && Array.isArray(data.conversations) ? data.conversations : [];
    state.conversations = list;
    renderSidebar();
  } catch (error) {
    if (!state.conversations.length && dom.sidebarList) {
      dom.sidebarList.innerHTML = '<p class="chats-empty">No se pudo cargar el historial de chats.</p>';
    }
  }
}

async function selectConversation(id) {
  state.activeId = id;
  state.pending = null;
  setChatDate(null);
  hideComposerError();
  renderSidebar();
  try {
    const detail = await getConversation(id);
    if (state.activeId !== id) return;
    state.detail = detail;
    state.thread = detail && Array.isArray(detail.messages) ? detail.messages : [];
    setChatDate(detail);
    renderChat();
  } catch (error) {
    if (state.activeId !== id) return;
    state.detail = null;
    state.thread = [];
    if (dom.thread) {
      dom.thread.innerHTML = '';
      const notice = document.createElement('div');
      notice.className = 'inline-notice is-error';
      notice.textContent = 'No se pudo cargar la conversación. Inténtalo de nuevo.';
      dom.thread.appendChild(notice);
    }
    updateCosts();
  }
}

async function ensureConversation() {
  if (state.activeId) return state.activeId;
  const created = await createConversation();
  state.activeId = created.id;
  state.detail = { id: created.id, created_at: created.created_at, name: created.name, message_count: 0, messages: [] };
  state.thread = [];
  setChatDate(state.detail);
  if (!state.conversations.some((c) => c.id === created.id)) {
    state.conversations.unshift({
      id: created.id,
      name: created.name,
      created_at: created.created_at,
      message_count: 0,
    });
  }
  renderSidebar();
  return created.id;
}

async function newChat() {
  try {
    const created = await createConversation();
    state.activeId = created.id;
    state.detail = { id: created.id, created_at: created.created_at, name: created.name, message_count: 0, messages: [] };
    state.thread = [];
    state.pending = null;
    setChatDate(state.detail);
    hideComposerError();
    if (!state.conversations.some((c) => c.id === created.id)) {
      state.conversations.unshift({
        id: created.id,
        name: created.name,
        created_at: created.created_at,
        message_count: 0,
      });
    }
    await refreshConversations();
    renderSidebar();
    renderChat();
    if (dom.input) dom.input.focus();
  } catch (error) {
    showComposerNotice('No se pudo crear un chat nuevo. Verifica la API e inténtalo de nuevo.', 'is-error');
  }
}

function handleSubmitError(error) {
  if (error instanceof ApiError) {
    if (error.status === 422 && error.code === 'out_of_scope') {
      showComposerNotice(error.message || DEFAULT_OUT_OF_SCOPE, 'is-warning');
      return;
    }
    if (error.status === 422 && error.code === 'query_too_short') {
      const min = Number(error.body && error.body.error && error.body.error.min_chars) || MIN_QUERY_CHARS;
      showComposerError(`La consulta debe tener al menos ${min} caracteres`);
      return;
    }
    if (error.status === 422) {
      showComposerNotice(error.message || 'La consulta no es válida. Revisa el texto e inténtalo de nuevo.', 'is-error');
      return;
    }
    if (error.status === 404) {
      showComposerNotice('La conversación ya no existe. Crea un chat nuevo e inténtalo de nuevo.', 'is-error');
      state.activeId = null;
      state.detail = null;
      state.thread = [];
      setChatDate(null);
      void refreshConversations();
      return;
    }
    if (error.status === 503) {
      showComposerNotice(
        'El servicio de clasificación no está disponible en este momento. Inténtalo de nuevo en unos segundos.',
        'is-error',
      );
      return;
    }
    showComposerNotice(error.message || DEFAULT_GENERIC_ERROR, 'is-error');
    return;
  }
  markApiDown();
  showComposerNotice(DEFAULT_GENERIC_ERROR, 'is-error');
}

async function handleSubmit(event) {
  event.preventDefault();
  if (!dom.input) return;
  if (visibleLength(dom.input.value) < MIN_QUERY_CHARS) {
    showComposerError('La consulta debe tener al menos 10 caracteres');
    dom.input.focus();
    return;
  }
  if (state.sending) return;
  const query = normalizeQuery(dom.input.value);
  hideComposerError();
  state.sending = true;
  state.pending = { query };
  renderChat();

  let conversationId;
  try {
    conversationId = await ensureConversation();
    const response = await postMessage(conversationId, query, makeIdempotencyKey());
    state.pending = null;
    try {
      const detail = await getConversation(conversationId);
      if (state.activeId === conversationId) {
        state.detail = detail;
        state.thread = detail && Array.isArray(detail.messages) ? detail.messages : [];
        setChatDate(detail);
      }
    } catch (reloadError) {
      const now = new Date().toISOString();
      const userMessage =
        (response && response.user_message) || { id: 'tmp_user', role: 'user', created_at: now, query_text: query };
      const assistantMessage =
        (response && response.assistant_message) || { id: 'tmp_assistant', role: 'assistant', created_at: now };
      if (!assistantMessage.answer_json) assistantMessage.answer_json = (response && response.answer) || null;
      state.thread.push(userMessage, assistantMessage);
    }
    state.sending = false;
    dom.input.value = '';
    await refreshConversations();
    renderSidebar();
    renderChat();
    dom.input.focus();
  } catch (error) {
    state.pending = null;
    state.sending = false;
    renderChat();
    handleSubmitError(error);
  }
}

function fillDemo(band) {
  const query = DEMO_QUERIES[band];
  if (!query || !dom.input) return;
  dom.input.value = query;
  hideComposerError();
  dom.input.focus();
}

/* ---------------- Top-level tabs ---------------- */

function activateTab(key) {
  const tabs = Array.from(document.querySelectorAll('[data-tab]'));
  const panels = Array.from(document.querySelectorAll('[data-panel]'));
  tabs.forEach((tab) => {
    const active = tab.getAttribute('data-tab') === key;
    tab.classList.toggle('is-active', active);
    tab.setAttribute('aria-selected', active ? 'true' : 'false');
  });
  panels.forEach((panel) => {
    const active = panel.getAttribute('data-panel') === key;
    panel.classList.toggle('is-active', active);
    panel.hidden = !active;
  });
  if (key === 'admin') {
    void loadSnapshot();
    void loadRuns();
    void loadRerankStatus();
  }
}

/* ---------------- Admin: reranker status (spec 027) ---------------- */

let rerankPollTimer = null;

function renderRerankStatus(status) {
  if (!dom.rerankBody) return;
  const text = rerankStatusText(status);
  const pct = rerankProgressPct(status);
  const bar =
    pct === null
      ? ''
      : '<div class="progress" aria-hidden="true"><span style="width:' + pct + '%"></span></div>';
  const model = status && status.model ? '<p class="hint">' + esc(status.model) + '</p>' : '';
  dom.rerankBody.innerHTML = '<p class="snapshot-empty">' + esc(text) + '</p>' + bar + model;
}

async function loadRerankStatus() {
  if (!dom.rerankBody) return;
  try {
    const status = await getRerankStatus();
    renderRerankStatus(status);
    if (rerankIsBusy(status)) {
      if (rerankPollTimer === null) {
        rerankPollTimer = window.setTimeout(() => {
          rerankPollTimer = null;
          void loadRerankStatus();
        }, POLL_INTERVAL_MS);
      }
    } else if (rerankPollTimer !== null) {
      window.clearTimeout(rerankPollTimer);
      rerankPollTimer = null;
    }
  } catch (error) {
    if (dom.rerankBody) {
      dom.rerankBody.innerHTML =
        '<p class="snapshot-empty">No se pudo consultar el estado del reranker.</p>';
    }
  }
}

/* ---------------- Admin: snapshot ---------------- */

function trimSha(sha) {
  const text = String(sha || '');
  if (!text) return '—';
  if (text.length <= 16) return text;
  return text.slice(0, 8) + '…' + text.slice(-6);
}

function snapshotStateHtml(value) {
  if (value === 'active') return '<span class="state ok">Activo</span>';
  if (value === 'failed') return '<span class="state fail">Fallido</span>';
  if (value === 'superseded') return '<span class="state neutral">Reemplazado</span>';
  return `<span class="state neutral">${esc(value || '—')}</span>`;
}

function renderSnapshot(snapshot) {
  if (!dom.snapshotBody) return;
  if (!snapshot || typeof snapshot !== 'object') {
    dom.snapshotBody.innerHTML = '<p class="snapshot-empty">Sin snapshot activo</p>';
    return;
  }
  const sha = snapshot.sha256 ? String(snapshot.sha256) : '';
  const rows = [
    ['dataset_version', esc(snapshot.dataset_version || '—')],
    ['schema_version', esc(snapshot.schema_version || '—')],
    ['effective_as_of', esc(snapshot.effective_as_of || '—')],
    ['Filas', esc(fmtNum(snapshot.rows))],
    ['Notas nacionales', esc(fmtNum(snapshot.notes))],
    ['Requisitos NOM', esc(fmtNum(snapshot.nom))],
    ['Reglas GIR', esc(fmtNum(snapshot.gir))],
    ['Chunks', esc(fmtNum(snapshot.chunks))],
    ['Estado', snapshotStateHtml(snapshot.state)],
    ['SHA-256', `<span title="${esc(sha)}">${esc(trimSha(sha))}</span>`],
  ];
  dom.snapshotBody.innerHTML =
    '<dl class="kv">' + rows.map(([key, value]) => `<dt>${esc(key)}</dt><dd>${value}</dd>`).join('') + '</dl>';
}

function renderSnapshotError() {
  if (!dom.snapshotBody) return;
  dom.snapshotBody.innerHTML = '<p class="snapshot-empty">No se pudo cargar el snapshot.</p>';
}

async function loadSnapshot() {
  try {
    const snapshot = await getSnapshot();
    state.snapshot = snapshot;
    markApiUp();
    renderSnapshot(snapshot);
    setDatasetPill(snapshot && snapshot.dataset_version ? snapshot.dataset_version : null);
  } catch (error) {
    state.snapshot = null;
    if (error instanceof ApiError && error.status === 404) {
      renderSnapshot(null);
      setDatasetPill(null);
    } else {
      renderSnapshotError();
      setDatasetPill(null);
    }
  }
}

/* ---------------- Admin: run history ---------------- */

function runStatusHtml(status) {
  const pair = RUN_STATUS[status];
  if (pair) return `<span class="state ${pair[1]}">${esc(pair[0])}</span>`;
  return `<span class="state neutral">${esc(status || '—')}</span>`;
}

function renderRuns(runs) {
  if (!dom.runsBody) return;
  if (runs === null) {
    dom.runsBody.innerHTML = '<tr><td colspan="6" class="runs-empty">No se pudo cargar el historial de ingestas.</td></tr>';
    return;
  }
  if (!runs.length) {
    dom.runsBody.innerHTML = '<tr><td colspan="6" class="runs-empty">Sin ingestas registradas.</td></tr>';
    return;
  }
  dom.runsBody.innerHTML = runs
    .map((run) => {
      const id = run.id || run.run_id || '—';
      const mode = RUN_MODE[run.mode] || run.mode || '—';
      return (
        '<tr>' +
        `<td>${esc(id)}</td>` +
        `<td>${esc(mode)}</td>` +
        `<td>${runStatusHtml(run.status)}</td>` +
        `<td>${esc(fmtNum(run.rows))}</td>` +
        `<td>${esc(fmtNum(run.chunks))}</td>` +
        `<td>${esc(formatRunDate(run.created_at))}</td>` +
        '</tr>'
      );
    })
    .join('');
}

async function loadRuns() {
  try {
    const data = await listIngestRuns(20);
    const runs = data && Array.isArray(data.runs) ? data.runs : [];
    renderRuns(runs);
  } catch (error) {
    renderRuns(null);
  }
}

/* ---------------- Admin: upload + ingest ---------------- */

function formatFileSize(bytes) {
  const n = Number(bytes) || 0;
  if (n >= 1048576) return (n / 1048576).toFixed(1) + ' MB';
  if (n >= 1024) return (n / 1024).toFixed(0) + ' KB';
  return n + ' B';
}

function renderFiles() {
  if (!dom.fileList) return;
  dom.fileList.innerHTML = '';
  state.files.forEach((entry, index) => {
    const li = document.createElement('li');
    li.innerHTML =
      `<span class="file-name">${esc(entry.name)}</span>` +
      `<span class="file-size">${esc(entry.sizeLabel)}</span>` +
      `<button class="file-remove" type="button" data-remove-file="${index}" aria-label="Quitar ${esc(entry.name)}">✕</button>`;
    dom.fileList.appendChild(li);
  });
  if (dom.ingestBtn) dom.ingestBtn.disabled = state.files.length === 0 || state.ingestRunning;
}

function addFiles(fileListLike) {
  if (!fileListLike) return;
  Array.from(fileListLike).forEach((file) => {
    if (!file || typeof file.name !== 'string') return;
    state.files.push({ file, name: file.name, sizeLabel: formatFileSize(file.size) });
  });
  renderFiles();
}

function removeFile(index) {
  if (index < 0 || index >= state.files.length) return;
  state.files.splice(index, 1);
  renderFiles();
}

function currentMode() {
  const checked = document.querySelector('input[name="ingest-mode"]:checked');
  return checked ? checked.value : 'replace';
}

function setIngestStatus(text, dataState) {
  if (!dom.ingestStatus) return;
  dom.ingestStatus.textContent = text;
  dom.ingestStatus.setAttribute('data-state', dataState);
}

function setProgress(pct) {
  if (!dom.progress) return;
  dom.progress.style.width = Math.max(0, Math.min(100, pct)) + '%';
}

function resetStages() {
  dom.stageEls.forEach((li) => li.classList.remove('is-done', 'is-failed'));
  setProgress(0);
}

function applyReportStages(report) {
  const status = report && report.status;
  if (status === 'completed' || status === 'unchanged') {
    dom.stageEls.forEach((li) => {
      li.classList.remove('is-failed');
      li.classList.add('is-done');
    });
    setProgress(100);
    return;
  }
  const byName = new Map();
  const stages = report && Array.isArray(report.stages) ? report.stages : [];
  for (const stage of stages) {
    if (stage && stage.stage) byName.set(stage.stage, stage);
  }
  let done = 0;
  dom.stageEls.forEach((li) => {
    li.classList.remove('is-done', 'is-failed');
    const stage = byName.get(li.getAttribute('data-stage'));
    if (!stage) return;
    if (stage.ok === false) li.classList.add('is-failed');
    else {
      li.classList.add('is-done');
      done += 1;
    }
  });
  const total = dom.stageEls.length || STAGE_ORDER.length;
  setProgress(Math.round((done / total) * 100));
}

function fillReport(report) {
  if (!dom.report) return;
  const set = (selector, value) => {
    const node = dom.report.querySelector(selector);
    if (node) node.textContent = value;
  };
  set('[data-report-rows]', fmtNum(report && report.rows));
  set('[data-report-chunks]', fmtNum(report && report.chunks));
  set('[data-report-quarantined]', fmtNum(report && report.quarantined));
  set('[data-report-duration]', formatDurationMs(report && report.duration_ms));
  dom.report.hidden = false;
}

function finishIngest(report) {
  const status = (report && report.status) || 'completed';
  applyReportStages(report);
  fillReport(report);
  if (status === 'completed') {
    setIngestStatus('Ingesta completada · snapshot disponible', 'completed');
  } else if (status === 'unchanged') {
    setIngestStatus('Sin cambios · el snapshot ya estaba indexado', 'completed');
  } else if (status === 'failed') {
    const detail = report && report.error ? ': ' + report.error : '';
    setIngestStatus('Ingesta fallida' + detail, 'failed');
  } else {
    setIngestStatus('Ingesta finalizada', 'completed');
  }
}

async function pollIngest(runId) {
  let report = null;
  for (let attempt = 0; attempt < MAX_INGEST_POLLS; attempt += 1) {
    if (attempt > 0) await sleep(POLL_INTERVAL_MS);
    report = await getIngestRun(runId);
    const status = report && report.status;
    applyReportStages(report);
    if (status !== 'queued' && status !== 'running') return report;
    setIngestStatus('Ejecutando ingesta…', 'running');
  }
  return report;
}

async function runIngest() {
  if (state.ingestRunning || state.files.length === 0) return;
  state.ingestRunning = true;
  if (dom.ingestBtn) dom.ingestBtn.disabled = true;
  if (dom.report) dom.report.hidden = true;
  resetStages();
  setIngestStatus('En cola…', 'queued');

  const formData = new FormData();
  state.files.forEach((entry) => formData.append('files', entry.file, entry.name));
  formData.append('mode', currentMode());

  try {
    const started = await postIngest(formData);
    const runId = started && started.run_id;
    if (!runId) throw new Error('La API no devolvió un run_id.');
    setIngestStatus('Ejecutando ingesta…', 'running');
    const report = await pollIngest(runId);
    finishIngest(report || started);
    await Promise.allSettled([loadSnapshot(), loadRuns()]);
  } catch (error) {
    const message = error && error.message ? error.message : 'error desconocido';
    setIngestStatus('No se pudo completar la ingesta: ' + message, 'failed');
  } finally {
    state.ingestRunning = false;
    if (dom.ingestBtn) dom.ingestBtn.disabled = state.files.length === 0;
  }
}

/* ---------------- Event wiring ---------------- */

function bindEvents() {
  if (dom.form) dom.form.addEventListener('submit', handleSubmit);
  if (dom.input) {
    dom.input.addEventListener('input', () => {
      if (
        dom.composerError &&
        !dom.composerError.hidden &&
        dom.composerError.classList.contains('inline-error') &&
        visibleLength(dom.input.value) >= MIN_QUERY_CHARS
      ) {
        hideComposerError();
      }
    });
  }
  if (dom.newChatBtn) dom.newChatBtn.addEventListener('click', newChat);

  document.querySelectorAll('[data-demo-band]').forEach((chip) => {
    chip.addEventListener('click', () => fillDemo(chip.getAttribute('data-demo-band')));
  });

  if (dom.themeBtn) {
    dom.themeBtn.addEventListener('click', () => {
      state.theme = state.theme === 'dark' ? 'light' : 'dark';
      applyTheme();
      savePrefs();
    });
  }
  if (dom.costsToggle) {
    dom.costsToggle.addEventListener('change', () => {
      state.costsVisible = dom.costsToggle.checked;
      applyCostsPref();
      savePrefs();
    });
  }
  if (dom.demoChipsToggle) {
    dom.demoChipsToggle.addEventListener('change', () => {
      state.demoChipsVisible = dom.demoChipsToggle.checked;
      applyDemoChipsPref();
      savePrefs();
    });
  }
  document.querySelectorAll('[data-tab]').forEach((tab) => {
    tab.addEventListener('click', () => activateTab(tab.getAttribute('data-tab')));
  });

  if (dom.sidebarList) {
    dom.sidebarList.addEventListener('click', (event) => {
      const item = event.target.closest('[data-chat-id]');
      if (!item) return;
      void selectConversation(item.getAttribute('data-chat-id'));
    });
  }

  if (dom.thread) {
    dom.thread.addEventListener('click', (event) => {
      const tab = event.target.closest('[data-ctab]');
      if (!tab) return;
      const card = tab.closest('.style-c');
      if (!card) return;
      card.querySelectorAll('[data-ctab]').forEach((candidate) => {
        const on = candidate === tab;
        candidate.classList.toggle('is-active', on);
        candidate.setAttribute('aria-selected', on ? 'true' : 'false');
      });
      card.querySelectorAll('[data-cpanel]').forEach((panel) => {
        panel.hidden = panel.getAttribute('data-cpanel') !== tab.getAttribute('data-ctab');
      });
    });
  }

  /* Admin: dropzone, files, ingest, run history */
  if (dom.dropzone && dom.fileInput) {
    dom.browseBtn && dom.browseBtn.addEventListener('click', (event) => {
      event.stopPropagation();
      dom.fileInput.click();
    });
    dom.dropzone.addEventListener('click', (event) => {
      if (event.target.closest('button')) return;
      dom.fileInput.click();
    });
    dom.dropzone.addEventListener('keydown', (event) => {
      if (event.key !== 'Enter' && event.key !== ' ') return;
      event.preventDefault();
      dom.fileInput.click();
    });
    dom.fileInput.addEventListener('change', () => {
      addFiles(dom.fileInput.files);
      dom.fileInput.value = '';
    });
    ['dragenter', 'dragover'].forEach((evt) => {
      dom.dropzone.addEventListener(evt, (event) => {
        event.preventDefault();
        dom.dropzone.classList.add('is-drag');
      });
    });
    ['dragleave', 'drop'].forEach((evt) => {
      dom.dropzone.addEventListener(evt, (event) => {
        event.preventDefault();
        dom.dropzone.classList.remove('is-drag');
      });
    });
    dom.dropzone.addEventListener('drop', (event) => {
      const transfer = event.dataTransfer;
      if (transfer && transfer.files) addFiles(transfer.files);
    });
  }
  if (dom.fileList) {
    dom.fileList.addEventListener('click', (event) => {
      const button = event.target.closest('[data-remove-file]');
      if (!button) return;
      removeFile(Number(button.getAttribute('data-remove-file')));
    });
  }
  if (dom.ingestBtn) dom.ingestBtn.addEventListener('click', () => void runIngest());
}

/* ---------------- Bootstrap ---------------- */

async function init() {
  bindDom();
  loadPrefs();
  applyTheme();
  applyCostsPref();
  applyDemoChipsPref();
  hideComposerError();
  renderFiles();
  renderChat();
  bindEvents();

  await Promise.allSettled([checkHealth(), loadSnapshot(), loadRuns(), loadRerankStatus()]);
  await refreshConversations();
  if (state.conversations.length) {
    await selectConversation(state.conversations[0].id);
  } else {
    renderSidebar();
    renderChat();
  }
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', () => void init());
} else {
  void init();
}

// Expose the read-only state for console debugging (nothing depends on it).
if (typeof window !== 'undefined') {
  window.CustomsUi = { state };
}
