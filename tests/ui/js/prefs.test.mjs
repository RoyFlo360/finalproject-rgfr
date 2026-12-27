/* node:test suite for ui/prefs.js (run through tests/unit/test_ui_prefs.py). */

import test from 'node:test';
import assert from 'node:assert/strict';

import { DEFAULT_PREFS, prefsForSave, prefsFromStored } from '../../../ui/prefs.js';

test('missing storage uses defaults with the example chips off', () => {
  const prefs = prefsFromStored(null);
  assert.equal(prefs.theme, 'light');
  assert.equal(prefs.showCosts, true);
  assert.equal(prefs.showDemoChips, false);
  assert.deepEqual(prefs, DEFAULT_PREFS);
});

test('legacy stored object without showDemoChips keeps chips off and costs on', () => {
  const prefs = prefsFromStored({ theme: 'dark', showCosts: false });
  assert.equal(prefs.theme, 'dark');
  assert.equal(prefs.showCosts, false);
  assert.equal(prefs.showDemoChips, false);
});

test('only a literal true enables the example chips', () => {
  assert.equal(prefsFromStored({ showDemoChips: true }).showDemoChips, true);
  assert.equal(prefsFromStored({ showDemoChips: 'true' }).showDemoChips, false);
  assert.equal(prefsFromStored({ showDemoChips: 1 }).showDemoChips, false);
});

test('save round-trips the three preferences', () => {
  const saved = prefsForSave({ theme: 'dark', costsVisible: false, demoChipsVisible: true });
  assert.deepEqual(saved, { theme: 'dark', showCosts: false, showDemoChips: true });
  assert.deepEqual(prefsFromStored(saved), {
    theme: 'dark',
    showCosts: false,
    showDemoChips: true,
  });
});

test('saving the default state keeps the chips off', () => {
  const saved = prefsForSave({ theme: 'light', costsVisible: true, demoChipsVisible: false });
  assert.deepEqual(saved, { theme: 'light', showCosts: true, showDemoChips: false });
});
