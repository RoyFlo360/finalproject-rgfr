/* node:test suite for ui/rerank-view.js (spec 027). */

import test from 'node:test';
import assert from 'node:assert/strict';

import { rerankIsBusy, rerankProgressPct, rerankStatusText } from '../../../ui/rerank-view.js';

test('status text covers disabled, pending, downloading, ready and unavailable', () => {
  assert.equal(rerankStatusText({ state: 'disabled' }), 'Desactivado (RERANK_ENABLED=false)');
  assert.equal(rerankStatusText({ state: 'pending' }), 'Pendiente de cargar');
  assert.equal(rerankStatusText({ state: 'ready' }), 'Modelo cargado');
  assert.equal(rerankStatusText({ state: 'downloading', progress: 0.42 }), 'Descargando… 42 %');
  assert.equal(rerankStatusText({ state: 'downloading', progress: null }), 'Descargando…');
  assert.equal(
    rerankStatusText({ state: 'unavailable', detail: 'ImportError' }),
    'No disponible (ImportError)',
  );
  assert.equal(rerankStatusText(null), 'Pendiente de cargar');
});

test('progress percent is only shown while downloading and is clamped 0..100', () => {
  assert.equal(rerankProgressPct({ state: 'downloading', progress: 0.426 }), 43);
  assert.equal(rerankProgressPct({ state: 'downloading', progress: 1.7 }), 100);
  assert.equal(rerankProgressPct({ state: 'downloading', progress: -0.2 }), 0);
  assert.equal(rerankProgressPct({ state: 'ready', progress: 1 }), null);
  assert.equal(rerankProgressPct({ state: 'downloading', progress: null }), null);
  assert.equal(rerankProgressPct(null), null);
});

test('the card keeps polling while pending or downloading only', () => {
  assert.equal(rerankIsBusy({ state: 'pending' }), true);
  assert.equal(rerankIsBusy({ state: 'downloading' }), true);
  assert.equal(rerankIsBusy({ state: 'ready' }), false);
  assert.equal(rerankIsBusy({ state: 'unavailable' }), false);
  assert.equal(rerankIsBusy({ state: 'disabled' }), false);
  assert.equal(rerankIsBusy(null), false);
});
