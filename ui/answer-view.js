/* Pure presentation helpers for answer cards (no DOM, no network).
 *
 * Imported by app.js; unit-tested with `node --test tests/ui/js`.
 * Confidence bands follow the numeric score (plan 4.7):
 *   >= 0.75 high (green), 0.50..0.74 mid (yellow), < 0.50 low (red + blink).
 * An abstained answer keeps `confidence.band="insufficient"` in the API
 * contract; the card still paints the score band and marks the card as
 * abstained through `insufficient` + the abstained note.
 */

export const UNKNOWN_CODE = '—';
export const ABSTAINED_DESC =
  'No se alcanzó el umbral de confianza para sugerir una fracción arancelaria.';

function rankOf(candidate) {
  return candidate && typeof candidate.rank === 'number' ? candidate.rank : 999;
}

/** Candidates ordered by rank (stable for equal ranks). */
export function orderedCandidates(answer) {
  const list = answer && Array.isArray(answer.candidates) ? answer.candidates : [];
  return list.slice().sort((a, b) => rankOf(a) - rankOf(b));
}

/** Best ranked candidate, or null. */
export function topCandidate(answer) {
  const ordered = orderedCandidates(answer);
  return ordered.length ? ordered[0] : null;
}

/** Candidate for an abstained card: the model's chosen candidate when present, else rank-1. */
export function headlineCandidate(answer) {
  const chosen = answer && answer.chosen_candidate;
  if (chosen && (chosen.formatted_code || chosen.code)) return chosen;
  return topCandidate(answer);
}

/** Code shown in the card header for a candidate (formatted code preferred). */
export function candidateCode(candidate) {
  if (!candidate) return UNKNOWN_CODE;
  return candidate.formatted_code || candidate.code || UNKNOWN_CODE;
}

/** Header model: answered result, abstained top-candidate reference, or none. */
export function answerHeadline(answer) {
  const result = answer && answer.result ? answer.result : null;
  if (result) {
    return {
      kind: 'result',
      code: result.formatted_code || result.code || UNKNOWN_CODE,
      desc: result.description || '',
      tag: '',
    };
  }
  const status = (answer && answer.status) || 'answered';
  if (status === 'abstained') {
    const top = headlineCandidate(answer);
    if (top) {
      return {
        kind: 'candidate',
        code: candidateCode(top),
        desc: top.reason || '',
        tag: 'Candidato principal · sin sugerencia',
      };
    }
    return { kind: 'abstained', code: UNKNOWN_CODE, desc: ABSTAINED_DESC, tag: '' };
  }
  return { kind: 'none', code: UNKNOWN_CODE, desc: '', tag: '' };
}

/** Confidence view model: percentage, visual band from the score, label, abstention flag. */
export function confidenceState(answer, message) {
  const rawScore = answer && answer.confidence ? answer.confidence.score : undefined;
  let pct = null;
  let score = null;
  if (typeof rawScore === 'number' && Number.isFinite(rawScore)) {
    score = rawScore;
    pct = Math.max(0, Math.min(100, Math.round(rawScore * 100)));
  } else if (
    message &&
    typeof message.confidence_score === 'number' &&
    Number.isFinite(message.confidence_score)
  ) {
    score = message.confidence_score / 100;
    pct = Math.max(0, Math.min(100, Math.round(message.confidence_score)));
  }
  const bandRaw = answer && answer.confidence ? answer.confidence.band : null;
  const status = (answer && answer.status) || (message && message.classification_status) || 'answered';
  const insufficient = status === 'abstained' || bandRaw === 'insufficient';

  // Bands follow the raw score (>= 0.75 high, 0.50..0.74 mid, < 0.50 low) so a
  // 74.6 % score stays yellow even though it rounds to "75%" on screen and a
  // 65 % abstained answer is yellow, not forced red by the insufficient band.
  let band;
  if (score != null) {
    band = score >= 0.75 ? 'high' : score >= 0.5 ? 'mid' : 'low';
  } else if (bandRaw === 'high') {
    band = 'high';
  } else if (bandRaw === 'medium') {
    band = 'mid';
  } else {
    band = 'low';
  }

  let label;
  if (score != null) {
    label = band === 'high' ? 'alta' : band === 'mid' ? 'media' : 'baja';
  } else {
    label = insufficient ? 'insuficiente' : band === 'high' ? 'alta' : band === 'mid' ? 'media' : 'baja';
  }
  return { pct, band, label, insufficient };
}

/** One-line description for a collapsed prior consult. */
export function collapseDescription(answer) {
  if (!answer) return UNKNOWN_CODE;
  if (answer.status === 'no_evidence') return 'Sin evidencia';
  if (answer.status === 'abstained') {
    const top = headlineCandidate(answer);
    if (top) return 'Abstención · ' + candidateCode(top);
    return 'Abstención';
  }
  return (answer.result && answer.result.description) || UNKNOWN_CODE;
}
