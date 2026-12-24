/* Proposal 5 (v2) — Estación de Clasificación behaviour.
   Used by mockups/05-estacion-v2.html and mockups/05-answer-styles.html.
   Exposes window.RAGMockV2 = { bandFor, scenarios }. */
(function () {
  'use strict';

  var SCENARIOS = {
    high: {
      score: 84, label: 'alta',
      titleLabel: 'Clasificación · lácteos',
      query: 'leche en polvo descremada para importar a México',
      code: '0402.10.01', description: 'Leche en polvo o en pastillas.',
      path: [
        ['04', 'Leche y productos lácteos; huevos de ave; miel natural.'],
        ['0402', 'Leche y nata (crema), concentradas o con azúcar.'],
        ['040210', 'En polvo, gránulos o demás formas sólidas, ≤ 1.5 % de materia grasa.'],
        ['04021001', 'Leche en polvo o en pastillas.']
      ],
      rates: [['IGI', '45 % ad valorem'], ['IGE', 'Exento'], ['Unidad', 'Kg'], ['Vigencia', 'desde 2022-12-12']],
      candidates: [['0402.10.01', 0.91], ['0402.10.99', 0.62]],
      summary: 'La mercancía es leche en polvo con menos de 1.5 % de materia grasa; la fracción específica 0402.10.01 prevalece sobre la residual.',
      steps: [
        'Se clasifica en el Capítulo 04 por ser producto lácteo (GIR 1).',
        'La partida 04.02 cubre leche en polvo o en pastillas (GIR 1).',
        'La fracción específica 0402.10.01 prevalece sobre la residual 0402.10.99 (GIR 6).'
      ],
      citations: [
        'Nota nacional capítulo 04, nota 1 — DOF, p. 12',
        'Partida 04.02 — LIGIE 2022, p. 220',
        'Fracción 0402.10.01 — SNICE, hoja 14'
      ],
      noms: ['NOM-222-SCFI/SAGARPA-2018 · numeral 1 · p. 481'],
      model: 'deepseek-flash', latency: 1.8, tokensIn: 4210, tokensOut: 512, cost: 0.0009
    },
    mid: {
      score: 62, label: 'media',
      titleLabel: 'Clasificación · bebidas',
      query: 'jugo de manzana en caja de 1 litro',
      code: '2009.71.01', description: 'Jugos de manzana, sin fermentar.',
      path: [
        ['20', 'Preparaciones de hortalizas, frutas u otros frutos.'],
        ['2009', 'Jugos de frutas u otros frutos, sin fermentar.'],
        ['200971', 'De manzana.'],
        ['20097101', 'Jugos de manzana, sin fermentar.']
      ],
      rates: [['IGI', '20 % ad valorem'], ['IGE', 'Exento'], ['Unidad', 'L'], ['Vigencia', 'desde 2020-07-01']],
      candidates: [['2009.71.01', 0.54], ['2202.99.99', 0.41]],
      summary: 'El producto parece ser un jugo de manzana; conviene confirmar si lleva azúcar añadida y el porcentaje de fruta para descartar la partida 22.02.',
      steps: [
        'Capítulo 20 por ser preparación de fruta (GIR 1).',
        'Partida 20.09 por ser jugo sin fermentar (GIR 1).',
        'Falta confirmar si el azúcar añadida cambia la partida (GIR 6).'
      ],
      citations: [
        'Partida 20.09 — LIGIE 2022, p. 312',
        'Fracción 2009.71.01 — SNICE, hoja 27',
        'Nota explicativa 20.09 — p. 4'
      ],
      noms: [],
      warning: 'La descripción no confirma azúcar añadida ni porcentaje de fruta.',
      model: 'deepseek-flash', latency: 2.1, tokensIn: 4680, tokensOut: 480, cost: 0.0011
    },
    low: {
      score: 38, label: 'baja',
      titleLabel: 'Clasificación · metalmecánica',
      query: 'repuesto metálico para máquina',
      code: '7326.90.99', description: 'Las demás manufacturas de hierro o acero.',
      path: [
        ['73', 'Manufacturas de fundición de hierro o acero.'],
        ['7326', 'Las demás manufacturas de hierro o acero.'],
        ['732690', 'Las demás.'],
        ['73269099', 'Las demás.']
      ],
      rates: [['IGI', '15 % ad valorem'], ['IGE', 'Exento'], ['Unidad', 'Pza'], ['Vigencia', 'desde 2022-12-12']],
      candidates: [['7326.90.99', 0.31], ['8487.90.99', 0.27], ['7326.19.99', 0.22]],
      summary: 'La descripción es demasiado vaga: no indica función, material exacto ni si es parte de máquina. El resultado es solo una hipótesis.',
      steps: [
        'Capítulo 73 por ser manufactura metálica (GIR 1, hipótesis).',
        'No se puede distinguir entre manufactura (73.26) y parte de máquina (84.87) sin más datos.',
        'Se requiere revisión humana antes de usar esta fracción.'
      ],
      citations: [
        'Partida 73.26 — LIGIE 2022, p. 521',
        'Partida 84.87 — LIGIE 2022, p. 598'
      ],
      noms: [],
      warning: 'Falta material, función y uso de la pieza. No uses este resultado sin revisión.',
      model: 'deepseek-flash', latency: 2.4, tokensIn: 5100, tokensOut: 655, cost: 0.0013
    }
  };

  var STORAGE_KEY = 'ragMockV2.state.v1';
  var DAY_MS = 24 * 60 * 60 * 1000;
  var CHEVRON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg>';

  function bandFor(score) {
    if (score >= 75) return 'high';
    if (score >= 50) return 'mid';
    return 'low';
  }

  function esc(value) {
    return String(value)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  function formatCost(value) { return '$' + value.toFixed(4); }

  function pad2(n) { return String(n).padStart(2, '0'); }

  function formatChatName(iso) {
    var d = new Date(iso);
    return pad2(d.getDate()) + '/' + pad2(d.getMonth() + 1) + '/' + d.getFullYear() +
      ' ' + pad2(d.getHours()) + ':' + pad2(d.getMinutes());
  }

  function startOfDay(ms) {
    var d = new Date(ms);
    d.setHours(0, 0, 0, 0);
    return d.getTime();
  }

  function dayGroupLabel(iso, now) {
    var diff = Math.round((startOfDay(now) - startOfDay(new Date(iso).getTime())) / DAY_MS);
    if (diff <= 0) return 'Hoy';
    if (diff === 1) return 'Ayer';
    var d = new Date(iso);
    var days = ['domingo', 'lunes', 'martes', 'miércoles', 'jueves', 'viernes', 'sábado'];
    return days[d.getDay()] + ' ' + pad2(d.getDate()) + '/' + pad2(d.getMonth() + 1);
  }

  /* ---------------- Answer renderers (three designs) ---------------- */

  function confidencePill(scenario, band) {
    var warnIcon = band === 'low'
      ? '<span class="warn-icon blink" aria-label="Advertencia: confianza baja">⚠</span>' : '';
    return '<div class="confidence conf-' + band + '" role="status" aria-label="Confianza ' + scenario.score + ' por ciento, banda ' + scenario.label + '">' +
      '<span class="conf-value">' + scenario.score + '%</span>' +
      '<span class="conf-label">confianza ' + scenario.label + '</span>' + warnIcon + '</div>';
  }

  function warningCallout(scenario, band) {
    if (!scenario.warning) return '';
    if (band === 'low') {
      return '<div class="confidence-callout conf-low" role="alert"><span class="warn-icon blink" aria-hidden="true">⚠</span><span><strong>Confianza baja.</strong> ' + esc(scenario.warning) + '</span></div>';
    }
    if (band === 'mid') {
      return '<div class="confidence-callout conf-mid"><span aria-hidden="true">ⓘ</span><span><strong>Confianza media.</strong> ' + esc(scenario.warning) + '</span></div>';
    }
    return '';
  }

  function footHtml() {
    return '<div class="answer-foot">' +
      '<div class="disclaimer">Sugerencia de apoyo a la revisión humana. No constituye una determinación legal ni una clasificación arancelaria vinculante.</div>' +
      '</div>';
  }

  function meterHtml(scenario, band) {
    return '<div class="conf-meter conf-' + band + '" role="img" aria-label="Confianza ' + scenario.score + '% de 100">' +
      '<span style="width:' + scenario.score + '%"></span>' +
      '<i class="mk mk-50" title="Umbral 50 %"></i><i class="mk mk-75" title="Umbral 75 %"></i>' +
      '</div>';
  }

  function ratesHtml(scenario) {
    return scenario.rates.map(function (item) {
      return '<div class="rate-row"><span>' + esc(item[0]) + '</span><strong>' + esc(item[1]) + '</strong></div>';
    }).join('');
  }

  function candidatesHtml(scenario) {
    return scenario.candidates.map(function (item) {
      return '<div class="cand"><code>' + esc(item[0]) + '</code><span class="cand-score">' + item[1].toFixed(2) + '</span></div>';
    }).join('');
  }

  /* Style C — candidates with an explicit, integer Score (e.g. "Score: 91%"). */
  function candidatesScoredHtml(scenario) {
    return scenario.candidates.map(function (item) {
      return '<div class="cand cand-scored"><code>' + esc(item[0]) + '</code>' +
        '<span class="cand-score"><span class="score-label">Score:</span> <strong>' + Math.round(item[1] * 100) + '%</strong></span></div>';
    }).join('');
  }

  /* Style C — contributions with values left-aligned next to their labels. */
  function ratesLeftHtml(scenario) {
    return '<div class="c-rates">' + scenario.rates.map(function (item) {
      return '<div class="c-rate"><span>' + esc(item[0]) + '</span><strong>' + esc(item[1]) + '</strong></div>';
    }).join('') + '</div>';
  }

  function candidateBarsHtml(scenario) {
    return scenario.candidates.map(function (item) {
      return '<div class="cand-bar"><code>' + esc(item[0]) + '</code>' +
        '<span class="bar"><span style="width:' + Math.round(item[1] * 100) + '%"></span></span>' +
        '<span class="cand-score">' + item[1].toFixed(2) + '</span></div>';
    }).join('');
  }

  function pathChipsHtml(scenario) {
    return '<ol class="path" aria-label="Ruta arancelaria">' + scenario.path.map(function (item) {
      return '<li><span class="path-code">' + esc(item[0]) + '</span><span class="path-desc">' + esc(item[1]) + '</span></li>';
    }).join('') + '</ol>';
  }

  function stepsHtml(scenario) {
    return '<ol class="steps">' + scenario.steps.map(function (s) { return '<li>' + esc(s) + '</li>'; }).join('') + '</ol>';
  }

  function citationsHtml(scenario) {
    var noms = scenario.noms.length
      ? '<div class="nom-line"><strong>NOM:</strong> ' + esc(scenario.noms.join(' · ')) + '</div>' : '';
    return '<ul class="citations-list">' + scenario.citations.map(function (c) { return '<li>' + esc(c) + '</li>'; }).join('') + '</ul>' + noms;
  }

  /* Style A — Ficha ejecutiva */
  function answerStyleA(scenario, band) {
    var stats = scenario.rates.map(function (r) {
      return '<div class="a-stat"><span>' + esc(r[0]) + '</span><strong>' + esc(r[1]) + '</strong></div>';
    }).join('');
    return '<div class="answer style-a" data-band="' + band + '" data-style="a">' +
      '<div class="answer-head">' +
        '<div class="result-code"><span class="code">' + esc(scenario.code) + '</span><span class="desc">' + esc(scenario.description) + '</span></div>' +
        confidencePill(scenario, band) +
      '</div>' +
      warningCallout(scenario, band) +
      meterHtml(scenario, band) +
      '<div class="a-stats">' + stats + '</div>' +
      '<div class="a-cols">' +
        '<div class="a-section"><h4>Justificación</h4><p class="a-summary">' + esc(scenario.summary) + '</p>' + stepsHtml(scenario) + '</div>' +
        '<div class="a-section"><h4>Candidatos</h4>' + candidatesHtml(scenario) + '</div>' +
      '</div>' +
      '<div class="a-section"><h4>Ruta arancelaria</h4>' + pathChipsHtml(scenario) + '</div>' +
      '<details><summary>Citaciones (' + scenario.citations.length + ')</summary>' + citationsHtml(scenario) + '</details>' +
      footHtml() +
    '</div>';
  }

  /* Style B — Ruta jerárquica */
  function answerStyleB(scenario, band) {
    var tree = scenario.path.map(function (item, i) {
      var leaf = i === scenario.path.length - 1 ? ' is-leaf' : '';
      return '<li class="tree-node' + leaf + '"><span class="tree-code">' + esc(item[0]) + '</span><span class="tree-desc">' + esc(item[1]) + '</span></li>';
    }).join('');
    var timeline = scenario.steps.map(function (s) { return '<li>' + esc(s) + '</li>'; }).join('');
    var label = band === 'low'
      ? '<span class="conf-ring-label conf-low blink">⚠ confianza ' + scenario.label + '</span>'
      : '<span class="conf-ring-label conf-' + band + '">confianza ' + scenario.label + '</span>';
    return '<div class="answer style-b" data-band="' + band + '" data-style="b">' +
      '<div class="b-head">' +
        '<div class="result-code"><span class="code">' + esc(scenario.code) + '</span><span class="desc">' + esc(scenario.description) + '</span></div>' +
        '<div class="b-conf">' +
          '<div class="conf-ring conf-' + band + '" style="--pct:' + scenario.score + '" role="img" aria-label="Confianza ' + scenario.score + '%">' +
            '<span class="conf-ring-val">' + scenario.score + '%</span>' +
          '</div>' + label +
        '</div>' +
      '</div>' +
      warningCallout(scenario, band) +
      '<div class="b-grid">' +
        '<div class="b-block"><h4>Ruta arancelaria</h4><ol class="tree">' + tree + '</ol></div>' +
        '<div>' +
          '<div class="b-block"><h4>Contribuciones</h4>' + ratesHtml(scenario) + '</div>' +
          '<div class="b-block"><h4>Candidatos</h4>' + candidateBarsHtml(scenario) + '</div>' +
        '</div>' +
      '</div>' +
      '<div class="b-why"><h4>Por qué</h4><p>' + esc(scenario.summary) + '</p><ol class="timeline">' + timeline + '</ol></div>' +
      '<div class="b-cites"><h4>Citaciones (' + scenario.citations.length + ')</h4><ul class="b-citations">' +
        scenario.citations.map(function (c) { return '<li>' + esc(c) + '</li>'; }).join('') + '</ul>' +
        (scenario.noms.length ? '<div class="nom-line"><strong>NOM:</strong> ' + esc(scenario.noms.join(' · ')) + '</div>' : '') +
      '</div>' +
      footHtml() +
    '</div>';
  }

  /* Style C — Pestañas */
  function answerStyleC(scenario, band) {
    var n = scenario.citations.length;
    return '<div class="answer style-c" data-band="' + band + '" data-style="c">' +
      '<div class="answer-head">' +
        '<div class="result-code"><span class="code">' + esc(scenario.code) + '</span><span class="desc">' + esc(scenario.description) + '</span></div>' +
        confidencePill(scenario, band) +
      '</div>' +
      warningCallout(scenario, band) +
      '<div class="c-tabs" role="tablist" aria-label="Detalle del resultado">' +
        '<button class="c-tab is-active" type="button" role="tab" data-ctab="resumen" aria-selected="true">Resumen</button>' +
        '<button class="c-tab" type="button" role="tab" data-ctab="ruta" aria-selected="false">Ruta (' + scenario.path.length + ')</button>' +
        '<button class="c-tab" type="button" role="tab" data-ctab="candidatos" aria-selected="false">Candidatos (' + scenario.candidates.length + ')</button>' +
      '</div>' +
      '<div class="c-panel" data-cpanel="resumen" role="tabpanel">' +
        '<h5>Justificación</h5><p class="c-summary">' + esc(scenario.summary) + '</p>' + stepsHtml(scenario) +
        '<h5>Contribuciones</h5>' + ratesLeftHtml(scenario) +
      '</div>' +
      '<div class="c-panel" data-cpanel="ruta" role="tabpanel" hidden>' + pathChipsHtml(scenario) + '</div>' +
      '<div class="c-panel" data-cpanel="candidatos" role="tabpanel" hidden>' + candidatesScoredHtml(scenario) + '</div>' +
      '<details class="c-cites"><summary>Citaciones (' + n + ')</summary>' + citationsHtml(scenario) + '</details>' +
      footHtml() +
    '</div>';
  }

  function renderAnswer(scenario, style) {
    var band = bandFor(scenario.score);
    var inner = style === 'b' ? answerStyleB(scenario, band)
      : style === 'c' ? answerStyleC(scenario, band)
      : answerStyleA(scenario, band);
    var art = document.createElement('article');
    art.className = 'msg assistant';
    art.setAttribute('data-band', band);
    art.setAttribute('data-score', String(scenario.score));
    art.innerHTML =
      '<div class="msg-meta">Customs Helper · respuesta simulada · ' + esc(scenario.model) + ' · ' + scenario.latency.toFixed(1) + ' s · ' +
        scenario.tokensIn.toLocaleString('en-US') + ' tok in / ' + scenario.tokensOut + ' out · ' + formatCost(scenario.cost) + '</div>' + inner;
    return art;
  }

  function renderExchange(scenario, userText, style) {
    var section = document.createElement('section');
    section.className = 'exchange';
    var user = document.createElement('article');
    user.className = 'msg user';
    var bubble = document.createElement('div');
    bubble.className = 'bubble';
    bubble.textContent = (userText && userText.trim()) ? userText.trim() : scenario.query;
    user.appendChild(bubble);
    section.appendChild(user);
    section.appendChild(renderAnswer(scenario, style));
    return section;
  }

  function collapsedExchange(scenario, userText, style) {
    var band = bandFor(scenario.score);
    var titleLabel = scenario.titleLabel || 'Clasificación';
    var query = (userText && userText.trim()) ? userText.trim() : scenario.query;
    var details = document.createElement('details');
    details.className = 'exchange prev-exchange';
    details.setAttribute('data-band', band);
    details.innerHTML =
      '<summary class="prev-summary" aria-label="' + esc(titleLabel) + ': ' + esc(query) + '. Confianza: ' + scenario.score + '%. ' + esc(scenario.description) + '">' +
        '<span class="conf-chip conf-' + band + '">Confianza: ' + scenario.score + '%</span>' +
        '<span class="prev-title">' + esc(titleLabel) + ': ' + esc(query) + '</span>' +
        '<span class="prev-desc">' + esc(scenario.description) + '</span>' +
        '<span class="prev-caret" aria-hidden="true">' + CHEVRON + '</span>' +
      '</summary>' +
      '<div class="prev-body"></div>';
    return details;
  }

  /* ---------------- Store ---------------- */

  function defaultStore(now) {
    var mk = function (id, offsetMs, exchanges, title) {
      return { id: id, createdAt: new Date(now - offsetMs).toISOString(), title: title || '', exchanges: exchanges };
    };
    return {
      activeId: 'conv_seed_today',
      prefs: { theme: 'light', showCosts: true, style: 'c' },
      conversations: [
        mk('conv_seed_today', 50 * 60 * 1000, [{ key: 'high', userText: SCENARIOS.high.query }]),
        mk('conv_seed_yday', (DAY_MS + 3 * 60 * 60 * 1000), [
          { key: 'mid', userText: SCENARIOS.mid.query },
          { key: 'low', userText: SCENARIOS.low.query }
        ]),
        mk('conv_seed_d3', (3 * DAY_MS + 5 * 3600 * 1000), [{ key: 'low', userText: SCENARIOS.low.query }]),
        mk('conv_seed_d6', (6 * DAY_MS + 90 * 60 * 1000), [{ key: 'mid', userText: SCENARIOS.mid.query }])
      ]
    };
  }

  function loadStore() {
    try {
      var raw = window.localStorage.getItem(STORAGE_KEY);
      if (!raw) return null;
      var s = JSON.parse(raw);
      if (!s || !Array.isArray(s.conversations)) return null;
      s.prefs = s.prefs || {};
      if (!s.prefs.theme) s.prefs.theme = 'light';
      if (typeof s.prefs.showCosts !== 'boolean') s.prefs.showCosts = true;
      if (s.v !== 2) { s.prefs.style = 'c'; s.v = 2; } // style C is the chosen default
      if (!s.prefs.style) s.prefs.style = 'c';
      return s;
    } catch (e) { return null; }
  }

  function saveStore(store) {
    try { window.localStorage.setItem(STORAGE_KEY, JSON.stringify(store)); } catch (e) { /* unavailable */ }
  }

  /* ---------------- Standalone gallery page ---------------- */

  function initGallery() {
    var roots = Array.prototype.slice.call(document.querySelectorAll('[data-gallery]'));
    if (!roots.length) return;
    roots.forEach(function (root) {
      var style = root.getAttribute('data-gallery') === 'mid' ? 'mid' : 'high';
      var scenario = SCENARIOS[style] || SCENARIOS.mid;
      var slot = root.getAttribute('data-gallery-slot') || 'a';
      var holder = root.querySelector('[data-gallery-slot="' + slot + '"]') || root;
      holder.appendChild(renderAnswer(scenario, slot));
    });
    document.addEventListener('click', function (event) {
      var tab = event.target.closest('[data-ctab]');
      if (!tab) return;
      var answer = tab.closest('.style-c');
      if (!answer) return;
      answer.querySelectorAll('[data-ctab]').forEach(function (t) {
        var on = t === tab;
        t.classList.toggle('is-active', on);
        t.setAttribute('aria-selected', on ? 'true' : 'false');
      });
      answer.querySelectorAll('[data-cpanel]').forEach(function (p) {
        p.hidden = p.getAttribute('data-cpanel') !== tab.getAttribute('data-ctab');
      });
    });
  }

  /* ---------------- Main mockup page ---------------- */

  function initApp() {
    var thread = document.querySelector('[data-chat-thread]');
    if (!thread) return;

    var root = document.documentElement;
    var store = loadStore() || defaultStore(Date.now());
    var form = document.querySelector('[data-chat-form]');
    var input = document.querySelector('[data-chat-input]');
    var newChatBtn = document.querySelector('[data-new-chat]');
    var sidebarList = document.querySelector('[data-chats-list]');
    var chatDateEl = document.querySelector('[data-chat-date]');
    var layout = document.querySelector('[data-helper-layout]');
    var costPane = document.querySelector('[data-cost-pane]');
    var themeBtn = document.querySelector('[data-theme-toggle]');
    var costsToggle = document.querySelector('[data-toggle-costs]');
    var styleBtns = Array.prototype.slice.call(document.querySelectorAll('[data-style]'));
    var styleHint = document.querySelector('[data-style-hint]');
    var cycle = ['mid', 'low', 'high'];
    var nextIndex = 0;

    function activeConv() {
      var c = store.conversations.filter(function (x) { return x.id === store.activeId; })[0];
      if (!c) {
        c = { id: 'conv_' + Date.now().toString(36), createdAt: new Date().toISOString(), title: '', exchanges: [] };
        store.conversations.unshift(c);
        store.activeId = c.id;
      }
      return c;
    }

    function applyTheme() {
      root.setAttribute('data-theme', store.prefs.theme);
      if (themeBtn) {
        themeBtn.setAttribute('aria-pressed', store.prefs.theme === 'dark' ? 'true' : 'false');
        themeBtn.innerHTML = store.prefs.theme === 'dark'
          ? '<span class="icon" aria-hidden="true">☀</span><span>Modo claro</span>'
          : '<span class="icon" aria-hidden="true">☾</span><span>Modo oscuro</span>';
      }
    }

    function applyCostsPref() {
      var on = store.prefs.showCosts !== false;
      if (layout) layout.classList.toggle('hide-costs', !on);
      if (costPane) costPane.hidden = !on;
      if (costsToggle) costsToggle.checked = on;
    }

    function applyStyle() {
      styleBtns.forEach(function (b) {
        var on = b.getAttribute('data-style') === store.prefs.style;
        b.classList.toggle('is-active', on);
        b.setAttribute('aria-pressed', on ? 'true' : 'false');
      });
      if (styleHint) {
        var map = { a: 'Ficha ejecutiva', b: 'Ruta jerárquica', c: 'Pestañas' };
        styleHint.textContent = map[store.prefs.style] || '';
      }
    }

    function totals(conv) {
      var t = { tokensIn: 0, tokensOut: 0, cost: 0, calls: 0 };
      conv.exchanges.forEach(function (ex) {
        var sc = SCENARIOS[ex.key];
        if (!sc) return;
        t.tokensIn += sc.tokensIn; t.tokensOut += sc.tokensOut; t.cost += sc.cost; t.calls += 1;
      });
      return t;
    }

    function setAll(selector, text) {
      document.querySelectorAll(selector).forEach(function (el) { el.textContent = text; });
    }

    function updateCosts() {
      var t = totals(activeConv());
      setAll('[data-cost-tokens-in]', t.tokensIn.toLocaleString('en-US'));
      setAll('[data-cost-tokens-out]', t.tokensOut.toLocaleString('en-US'));
      setAll('[data-cost-total-tokens]', (t.tokensIn + t.tokensOut).toLocaleString('en-US'));
      setAll('[data-cost-cost]', formatCost(t.cost));
      setAll('[data-cost-calls]', String(t.calls));
    }

    function renderSidebar() {
      if (!sidebarList) return;
      var now = Date.now();
      var week = store.conversations.filter(function (c) {
        return now - new Date(c.createdAt).getTime() <= 7 * DAY_MS;
      }).sort(function (a, b) { return new Date(b.createdAt) - new Date(a.createdAt); });
      sidebarList.innerHTML = '';
      var currentLabel = null;
      week.forEach(function (c) {
        var label = dayGroupLabel(c.createdAt, now);
        if (label !== currentLabel) {
          currentLabel = label;
          var g = document.createElement('div');
          g.className = 'chat-group';
          g.textContent = label;
          sidebarList.appendChild(g);
        }
        var btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'chat-item' + (c.id === store.activeId ? ' is-active' : '');
        btn.setAttribute('data-chat-id', c.id);
        btn.setAttribute('aria-current', c.id === store.activeId ? 'true' : 'false');
        var n = c.exchanges.length;
        btn.innerHTML = '<span class="chat-name">' + esc(formatChatName(c.createdAt)) + '</span>' +
          '<span class="chat-meta">' + (n === 0 ? 'Sin consultas' : n + (n === 1 ? ' consulta' : ' consultas')) + '</span>';
        sidebarList.appendChild(btn);
      });
    }

    function renderChat() {
      var conv = activeConv();
      if (chatDateEl) chatDateEl.textContent = formatChatName(conv.createdAt);
      thread.innerHTML = '';
      var count = conv.exchanges.length;
      conv.exchanges.forEach(function (ex, idx) {
        var scenario = SCENARIOS[ex.key];
        if (!scenario) return;
        var node;
        if (idx < count - 1) {
          node = collapsedExchange(scenario, ex.userText, store.prefs.style);
          var body = node.querySelector('.prev-body');
          var fresh = renderExchange(scenario, ex.userText, store.prefs.style);
          while (fresh.firstChild) body.appendChild(fresh.firstChild);
        } else {
          node = renderExchange(scenario, ex.userText, store.prefs.style);
        }
        thread.appendChild(node);
      });
      if (!count) {
        var empty = document.createElement('div');
        empty.className = 'chat-empty';
        empty.textContent = 'Nueva conversación. Describe la mercancía que quieres clasificar para comenzar.';
        thread.appendChild(empty);
      }
      updateCosts();
      thread.scrollTop = thread.scrollHeight;
    }

    function renderAll() {
      applyTheme();
      applyCostsPref();
      applyStyle();
      renderSidebar();
      renderChat();
      saveStore(store);
    }

    function addExchange(key, userText) {
      var scenario = SCENARIOS[key];
      if (!scenario) return;
      var conv = activeConv();
      var query = (userText && userText.trim()) ? userText.trim() : scenario.query;
      conv.exchanges.push({ key: key, userText: query });
      renderChat();
      renderSidebar();
      saveStore(store);
    }

    document.querySelectorAll('[data-demo-band]').forEach(function (chip) {
      chip.addEventListener('click', function () {
        addExchange(chip.getAttribute('data-demo-band'));
        if (input) input.focus();
      });
    });

    if (form && input) {
      form.addEventListener('submit', function (event) {
        event.preventDefault();
        var text = input.value.trim();
        if (!text) return;
        var key = cycle[nextIndex % cycle.length];
        nextIndex += 1;
        addExchange(key, text);
        input.value = '';
      });
    }

    if (newChatBtn) {
      newChatBtn.addEventListener('click', function () {
        var conv = { id: 'conv_' + Date.now().toString(36) + Math.random().toString(36).slice(2, 6),
          createdAt: new Date().toISOString(), title: '', exchanges: [] };
        store.conversations.unshift(conv);
        store.activeId = conv.id;
        renderAll();
        if (input) input.focus();
      });
    }

    if (sidebarList) {
      sidebarList.addEventListener('click', function (event) {
        var item = event.target.closest('[data-chat-id]');
        if (!item) return;
        store.activeId = item.getAttribute('data-chat-id');
        renderAll();
      });
    }

    if (themeBtn) {
      themeBtn.addEventListener('click', function () {
        store.prefs.theme = store.prefs.theme === 'dark' ? 'light' : 'dark';
        applyTheme();
        saveStore(store);
      });
    }

    if (costsToggle) {
      costsToggle.addEventListener('change', function () {
        store.prefs.showCosts = costsToggle.checked;
        applyCostsPref();
        saveStore(store);
      });
    }

    styleBtns.forEach(function (b) {
      b.addEventListener('click', function () {
        store.prefs.style = b.getAttribute('data-style');
        applyStyle();
        renderChat();
        saveStore(store);
      });
    });

    // Tabs inside style-C answers (delegated)
    thread.addEventListener('click', function (event) {
      var tab = event.target.closest('[data-ctab]');
      if (!tab) return;
      var answer = tab.closest('.style-c');
      if (!answer) return;
      answer.querySelectorAll('[data-ctab]').forEach(function (t) {
        var on = t === tab;
        t.classList.toggle('is-active', on);
        t.setAttribute('aria-selected', on ? 'true' : 'false');
      });
      answer.querySelectorAll('[data-cpanel]').forEach(function (p) {
        p.hidden = p.getAttribute('data-cpanel') !== tab.getAttribute('data-ctab');
      });
    });

    // Tabs: top-level tablist
    var tabs = Array.prototype.slice.call(document.querySelectorAll('[data-tab]'));
    var panels = Array.prototype.slice.call(document.querySelectorAll('[data-panel]'));
    function activate(key) {
      tabs.forEach(function (tab) {
        var active = tab.getAttribute('data-tab') === key;
        tab.classList.toggle('is-active', active);
        tab.setAttribute('aria-selected', active ? 'true' : 'false');
      });
      panels.forEach(function (panel) {
        var active = panel.getAttribute('data-panel') === key;
        panel.classList.toggle('is-active', active);
        panel.hidden = !active;
      });
    }
    tabs.forEach(function (tab) {
      tab.addEventListener('click', function () { activate(tab.getAttribute('data-tab')); });
    });

    renderAll();
  }

  /* ---------------- Admin behaviour (same contract as v1) ---------------- */

  function initAdmin() {
    var dropzone = document.querySelector('[data-dropzone]');
    if (!dropzone) return;
    var fileInput = document.querySelector('[data-file-input]');
    var browseBtn = document.querySelector('[data-browse-btn]');
    var demoBtn = document.querySelector('[data-demo-file]');
    var fileList = document.querySelector('[data-file-list]');
    var ingestBtn = document.querySelector('[data-ingest-btn]');
    var statusEl = document.querySelector('[data-ingest-status]');
    var progressEl = document.querySelector('[data-progress]');
    var reportEl = document.querySelector('[data-report]');
    var runsBody = document.querySelector('[data-runs-body]');
    var stages = Array.prototype.slice.call(document.querySelectorAll('[data-stage]'));
    var files = [];
    var running = false;

    function formatBytes(bytes) {
      if (bytes >= 1048576) return (bytes / 1048576).toFixed(1) + ' MB';
      if (bytes >= 1024) return (bytes / 1024).toFixed(0) + ' KB';
      return bytes + ' B';
    }
    function renderFiles() {
      if (!fileList) return;
      fileList.innerHTML = '';
      files.forEach(function (file) {
        var li = document.createElement('li');
        var name = document.createElement('span'); name.className = 'file-name'; name.textContent = file.name;
        var size = document.createElement('span'); size.className = 'file-size'; size.textContent = file.sizeLabel;
        li.appendChild(name); li.appendChild(size); fileList.appendChild(li);
      });
      if (ingestBtn) ingestBtn.disabled = files.length === 0 || running;
    }
    function addFiles(list) {
      Array.prototype.forEach.call(list, function (file) {
        files.push({ name: file.name, sizeLabel: file.sizeLabel || formatBytes(file.size || 0) });
      });
      renderFiles();
    }
    if (browseBtn && fileInput) browseBtn.addEventListener('click', function (e) { e.stopPropagation(); fileInput.click(); });
    if (fileInput) fileInput.addEventListener('change', function () { addFiles(fileInput.files); fileInput.value = ''; });
    if (demoBtn) demoBtn.addEventListener('click', function (e) { e.stopPropagation(); addFiles([{ name: 'arancel_mx.duckdb', sizeLabel: '39.1 MB' }]); });
    dropzone.addEventListener('click', function (e) { if (!e.target.closest('button')) { if (fileInput) fileInput.click(); } });
    ['dragenter', 'dragover'].forEach(function (evt) {
      dropzone.addEventListener(evt, function (e) { e.preventDefault(); dropzone.classList.add('is-drag'); });
    });
    ['dragleave', 'drop'].forEach(function (evt) {
      dropzone.addEventListener(evt, function (e) { e.preventDefault(); dropzone.classList.remove('is-drag'); });
    });
    dropzone.addEventListener('drop', function (e) {
      if (e.dataTransfer && e.dataTransfer.files) addFiles(e.dataTransfer.files);
    });

    var REPORT = {
      replace: { rows: '26,648', chunks: '36,421', quarantined: '0', duration: '42.8 s', mode: 'Reemplazar snapshot' },
      append: { rows: '3', chunks: '148', quarantined: '0', duration: '1.9 s', mode: 'Añadir documentos' }
    };
    function setReport(report) {
      if (!reportEl) return;
      var map = { '[data-report-rows]': report.rows, '[data-report-chunks]': report.chunks,
        '[data-report-quarantined]': report.quarantined, '[data-report-duration]': report.duration };
      Object.keys(map).forEach(function (sel) {
        var node = reportEl.querySelector(sel);
        if (node) node.textContent = map[sel];
      });
      reportEl.hidden = false;
    }
    function currentMode() {
      var checked = document.querySelector('input[name="ingest-mode"]:checked');
      return checked ? checked.value : 'replace';
    }
    function addRunRow(modeKey) {
      if (!runsBody) return;
      var report = REPORT[modeKey];
      var row = document.createElement('tr');
      var stamp = new Date();
      row.innerHTML = '<td>run_' + Date.now().toString(36).toUpperCase() + '</td>' +
        '<td>' + esc(report.mode) + '</td><td><span class="state ok">Completada</span></td>' +
        '<td>' + esc(report.rows) + '</td><td>' + esc(report.chunks) + '</td>' +
        '<td>hoy ' + pad2(stamp.getHours()) + ':' + pad2(stamp.getMinutes()) + '</td>';
      runsBody.insertBefore(row, runsBody.firstChild);
    }
    function runIngest() {
      if (running || files.length === 0) return;
      running = true;
      if (ingestBtn) ingestBtn.disabled = true;
      if (reportEl) reportEl.hidden = true;
      stages.forEach(function (s) { s.classList.remove('is-done'); });
      if (progressEl) progressEl.style.width = '0%';
      if (statusEl) { statusEl.textContent = 'En cola…'; statusEl.setAttribute('data-state', 'queued'); }
      var modeKey = currentMode();
      var total = stages.length;
      var step = 0;
      window.setTimeout(function () {
        if (statusEl) { statusEl.textContent = 'Ejecutando ingesta…'; statusEl.setAttribute('data-state', 'running'); }
        var timer = window.setInterval(function () {
          if (step < total) {
            stages[step].classList.add('is-done');
            step += 1;
            if (progressEl) progressEl.style.width = Math.round((step / total) * 100) + '%';
          } else {
            window.clearInterval(timer);
            if (progressEl) progressEl.style.width = '100%';
            if (statusEl) { statusEl.textContent = 'Ingesta completada · snapshot disponible'; statusEl.setAttribute('data-state', 'completed'); }
            setReport(REPORT[modeKey]);
            addRunRow(modeKey);
            running = false;
            if (ingestBtn) ingestBtn.disabled = files.length === 0;
          }
        }, 170);
      }, 320);
    }
    if (ingestBtn) ingestBtn.addEventListener('click', runIngest);
    renderFiles();
  }

  document.addEventListener('DOMContentLoaded', function () {
    initGallery();
    initApp();
    initAdmin();
  });

  window.RAGMockV2 = { bandFor: bandFor, scenarios: SCENARIOS, formatChatName: formatChatName };
})();
