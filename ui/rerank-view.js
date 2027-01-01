/* Pure presentation helpers for the reranker status card (spec 027).
 *
 * No DOM: unit-tested with node --test (tests/ui/js/rerank_view.test.mjs).
 */

/** Human label for a /v1/rerank/status payload (Spanish UI copy). */
export function rerankStatusText(status) {
  const state = (status && status.state) || 'pending';
  const pct =
    status && typeof status.progress === 'number'
      ? Math.round(status.progress * 100)
      : null;
  if (state === 'disabled') return 'Desactivado (RERANK_ENABLED=false)';
  if (state === 'ready') return 'Modelo cargado';
  if (state === 'downloading') {
    return pct !== null ? 'Descargando… ' + pct + ' %' : 'Descargando…';
  }
  if (state === 'unavailable') {
    return 'No disponible' + (status && status.detail ? ' (' + status.detail + ')' : '');
  }
  if (state === 'pending') return 'Pendiente de cargar';
  return state;
}

/** Integer percent 0..100 for the progress bar, or null when not downloading. */
export function rerankProgressPct(status) {
  if (!status || status.state !== 'downloading') return null;
  if (typeof status.progress !== 'number') return null;
  return Math.max(0, Math.min(100, Math.round(status.progress * 100)));
}

/** True while the UI should keep polling /v1/rerank/status. */
export function rerankIsBusy(status) {
  const state = (status && status.state) || '';
  return state === 'pending' || state === 'downloading';
}
