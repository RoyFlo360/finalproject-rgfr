/* node:test suite for ui/answer-view.js (run through tests/unit/test_ui_answer_view.py). */

import test from 'node:test';
import assert from 'node:assert/strict';

import {
  answerHeadline,
  candidateCode,
  collapseDescription,
  confidenceState,
  headlineCandidate,
  orderedCandidates,
  topCandidate,
} from '../../../ui/answer-view.js';

const ABSTAINED_65 = {
  status: 'abstained',
  result: null,
  confidence: { score: 0.6494, band: 'insufficient', threshold: 0.7 },
  candidates: [
    { rank: 2, code: '5203000100', formatted_code: '5203.00.01 00', score: 0.0164, reason: 'Algodón cardado o peinado.' },
    { rank: 1, code: '5208199102', formatted_code: '5208.19.91 02', score: 0.0257, reason: 'Con un contenido de algodón igual al 100%.' },
  ],
  missing_evidence: [{ kind: 'partida', detail: 'Falta evidencia.', needed_to_decide: true }],
};

const ANSWERED_HIGH = {
  status: 'answered',
  result: { code: '04021001', formatted_code: '0402.10.01', description: 'Leche en polvo o en pastillas.' },
  confidence: { score: 0.84, band: 'high', threshold: 0.7 },
  candidates: [{ rank: 1, code: '04021001', formatted_code: '0402.10.01', score: 0.6 }],
};

test('an abstained 65 % answer is yellow (mid), not forced red', () => {
  const cs = confidenceState(ABSTAINED_65, null);
  assert.equal(cs.pct, 65);
  assert.equal(cs.band, 'mid');
  assert.equal(cs.label, 'media');
  assert.equal(cs.insufficient, true);
});

test('abstained below 50 % stays low (red) and flagged', () => {
  const cs = confidenceState({ ...ABSTAINED_65, confidence: { score: 0.44, band: 'insufficient' } }, null);
  assert.equal(cs.band, 'low');
  assert.equal(cs.label, 'baja');
  assert.equal(cs.insufficient, true);
});

test('band thresholds follow the raw score, not the rounded percentage', () => {
  assert.equal(confidenceState({ confidence: { score: 0.746, band: 'medium' } }, null).band, 'mid');
  assert.equal(confidenceState({ confidence: { score: 0.75, band: 'high' } }, null).band, 'high');
  assert.equal(confidenceState({ confidence: { score: 0.5, band: 'medium' } }, null).band, 'mid');
});

test('a score-less abstained answer keeps the insuficiente label', () => {
  const cs = confidenceState({ status: 'abstained', confidence: { band: 'insufficient' } }, null);
  assert.equal(cs.pct, null);
  assert.equal(cs.band, 'low');
  assert.equal(cs.label, 'insuficiente');
  assert.equal(cs.insufficient, true);
});

test('message confidence_score is used when the answer has no confidence block', () => {
  const cs = confidenceState(null, { confidence_score: 65, classification_status: 'abstained' });
  assert.equal(cs.pct, 65);
  assert.equal(cs.band, 'mid');
  assert.equal(cs.label, 'media');
  assert.equal(cs.insufficient, true);
});

test('answered high-confidence card is green', () => {
  const cs = confidenceState(ANSWERED_HIGH, null);
  assert.deepEqual(
    { pct: cs.pct, band: cs.band, label: cs.label, insufficient: cs.insufficient },
    { pct: 84, band: 'high', label: 'alta', insufficient: false },
  );
});

test('abstained header shows the top candidate code as a non-suggestion reference', () => {
  const head = answerHeadline(ABSTAINED_65);
  assert.equal(head.kind, 'candidate');
  assert.equal(head.code, '5208.19.91 02');
  assert.equal(head.desc, 'Con un contenido de algodón igual al 100%.');
  assert.match(head.tag, /sin sugerencia/);
});

test('abstained header prefers the chosen candidate over retrieval rank-1 (spec 025)', () => {
  const answer = {
    ...ABSTAINED_65,
    chosen_candidate: {
      rank: 2,
      code: '5203000100',
      formatted_code: '5203.00.01 00',
      score: 0.0164,
      reason: 'Algodón cardado o peinado.',
    },
  };
  const head = answerHeadline(answer);
  assert.equal(head.kind, 'candidate');
  assert.equal(head.code, '5203.00.01 00');
  assert.equal(head.desc, 'Algodón cardado o peinado.');
  assert.match(head.tag, /sin sugerencia/);
  assert.equal(collapseDescription(answer), 'Abstención · 5203.00.01 00');
});

test('abstained header falls back to rank-1 when chosen_candidate is empty', () => {
  const head = answerHeadline({ ...ABSTAINED_65, chosen_candidate: null });
  assert.equal(head.code, '5208.19.91 02');
  assert.equal(headlineCandidate({ ...ABSTAINED_65, chosen_candidate: {} }).code, '5208199102');
});

test('abstained header without candidates shows a dash and the abstention message', () => {
  const head = answerHeadline({ status: 'abstained', result: null, candidates: [], confidence: { score: 0, band: 'insufficient' } });
  assert.equal(head.kind, 'abstained');
  assert.equal(head.code, '—');
  assert.match(head.desc, /umbral de confianza/);
});

test('answered header shows the result code and description', () => {
  const head = answerHeadline(ANSWERED_HIGH);
  assert.deepEqual(head, {
    kind: 'result',
    code: '0402.10.01',
    desc: 'Leche en polvo o en pastillas.',
    tag: '',
  });
});

test('candidates are ordered by rank and the top one is picked', () => {
  assert.equal(topCandidate(ABSTAINED_65).code, '5208199102');
  assert.equal(orderedCandidates(ABSTAINED_65)[0].rank, 1);
  assert.equal(candidateCode(null), '—');
});

test('collapsed row description exposes the candidate code on abstention', () => {
  assert.equal(collapseDescription(ABSTAINED_65), 'Abstención · 5208.19.91 02');
  assert.equal(collapseDescription({ status: 'abstained', candidates: [] }), 'Abstención');
  assert.equal(collapseDescription(ANSWERED_HIGH), 'Leche en polvo o en pastillas.');
  assert.equal(collapseDescription({ status: 'no_evidence' }), 'Sin evidencia');
});
