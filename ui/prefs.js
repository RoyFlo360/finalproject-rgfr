/* Pure preference helpers for the web UI (no DOM, no network).
 *
 * Imported by app.js; unit-tested with `node --test tests/ui/js`.
 * Stored under localStorage key `customsRagUi.v1`. The example chips are a
 * demo affordance and default to OFF (spec 008); theme and costs keep their
 * original defaults so existing stored objects keep working.
 */

export const DEFAULT_PREFS = Object.freeze({
  theme: 'light',
  showCosts: true,
  showDemoChips: false,
});

/** Normalize a stored localStorage object into the three UI preferences. */
export function prefsFromStored(stored) {
  const source = stored && typeof stored === 'object' ? stored : {};
  return {
    theme: source.theme === 'dark' ? 'dark' : DEFAULT_PREFS.theme,
    // Legacy behavior: costs stay visible unless explicitly stored as false.
    showCosts: source.showCosts !== false,
    // Strict: only a literal true enables the example chips.
    showDemoChips: source.showDemoChips === true,
  };
}

/** Serialize the UI state to the object persisted in localStorage. */
export function prefsForSave(state) {
  const source = state && typeof state === 'object' ? state : {};
  return {
    theme: source.theme === 'dark' ? 'dark' : DEFAULT_PREFS.theme,
    showCosts: source.costsVisible !== false,
    showDemoChips: source.demoChipsVisible === true,
  };
}
