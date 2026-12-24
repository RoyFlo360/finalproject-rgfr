/* Shared interactive behaviour for all five UI proposals.
   Exposes window.RAGMock.bandFor(score) for confidence thresholds:
   >= 75 high (green), 50..74 medium (yellow), < 50 low (red + blinking warning). */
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
      warning: 'Confianza media: la descripción no confirma azúcar añadida ni porcentaje de fruta.',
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
      warning: 'Confianza baja: falta material, función y uso de la pieza. No uses este resultado sin revisión.',
      model: 'deepseek-flash', latency: 2.4, tokensIn: 5100, tokensOut: 655, cost: 0.0013
    }
  };

  function bandFor(score) {
    if (score >= 75) return 'high';
    if (score >= 50) return 'mid';
    return 'low';
  }

  function esc(value) {
    return String(value)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function formatCost(value) {
    return '$' + value.toFixed(4);
  }

  function renderAssistant(scenario) {
    var band = bandFor(scenario.score);
    var art = document.createElement('article');
    art.className = 'msg assistant';
    art.setAttribute('data-band', band);
    art.setAttribute('data-score', String(scenario.score));

    var pathHtml = scenario.path.map(function (item) {
      return '<li><span class="path-code">' + esc(item[0]) + '</span><span class="path-desc">' + esc(item[1]) + '</span></li>';
    }).join('');

    var ratesHtml = scenario.rates.map(function (item) {
      return '<div class="rate-row"><span>' + esc(item[0]) + '</span><strong>' + esc(item[1]) + '</strong></div>';
    }).join('');

    var candidatesHtml = scenario.candidates.map(function (item) {
      return '<div class="cand"><code>' + esc(item[0]) + '</code><span class="cand-score">' + item[1].toFixed(2) + '</span></div>';
    }).join('');

    var stepsHtml = scenario.steps.map(function (step) {
      return '<li>' + esc(step) + '</li>';
    }).join('');

    var citationsHtml = scenario.citations.map(function (cit) {
      return '<li>' + esc(cit) + '</li>';
    }).join('');

    var nomsHtml = scenario.noms.length
      ? '<div class="nom-line"><strong>NOM:</strong> ' + esc(scenario.noms.join(' · ')) + '</div>'
      : '';

    var warningCallout = band === 'low'
      ? '<div class="confidence-callout conf-low" role="alert"><span class="warn-icon blink" aria-hidden="true">⚠</span><span><strong>Confianza baja.</strong> ' + esc(scenario.warning) + '</span></div>'
      : (band === 'mid'
        ? '<div class="confidence-callout conf-mid" style="color:var(--conf-mid);background:var(--conf-mid-bg);"><span aria-hidden="true">ⓘ</span><span><strong>Confianza media.</strong> ' + esc(scenario.warning) + '</span></div>'
        : '');

    var warnIcon = band === 'low'
      ? '<span class="warn-icon blink" aria-label="Advertencia: confianza baja" title="Confianza baja">⚠</span>'
      : '';

    art.innerHTML =
      '<div class="msg-meta">Customs Helper · respuesta simulada · ' + esc(scenario.model) + ' · ' + scenario.latency.toFixed(1) + ' s · ' +
        scenario.tokensIn.toLocaleString('en-US') + ' tok in / ' + scenario.tokensOut + ' out · ' + formatCost(scenario.cost) + '</div>' +
      '<div class="answer">' +
        '<div class="answer-head">' +
          '<div class="result-code"><span class="code">' + esc(scenario.code) + '</span><span class="desc">' + esc(scenario.description) + '</span></div>' +
          '<div class="confidence conf-' + band + '" role="status" aria-label="Confianza ' + scenario.score + ' por ciento, banda ' + scenario.label + '">' +
            '<span class="conf-value">' + scenario.score + '%</span>' +
            '<span class="conf-label">confianza ' + scenario.label + '</span>' + warnIcon +
          '</div>' +
        '</div>' +
        warningCallout +
        '<ol class="path" aria-label="Ruta arancelaria">' + pathHtml + '</ol>' +
        '<div class="result-grid">' +
          '<div class="block"><h4>Contribuciones</h4>' + ratesHtml + '</div>' +
          '<div class="block"><h4>Candidatos</h4>' + candidatesHtml + '</div>' +
        '</div>' +
        '<details open><summary>Justificación y evidencia</summary>' +
          '<p>' + esc(scenario.summary) + '</p>' +
          '<ol class="steps">' + stepsHtml + '</ol>' +
        '</details>' +
        '<details><summary>Citaciones (' + scenario.citations.length + ')</summary>' +
          '<ul class="citations-list">' + citationsHtml + '</ul>' + nomsHtml +
        '</details>' +
        '<div class="answer-foot">' +
          '<div class="disclaimer">Sugerencia de apoyo a la revisión humana. No constituye una determinación legal ni una clasificación arancelaria vinculante.</div>' +
          '<div class="verdict">Revisión humana: <strong>pendiente</strong></div>' +
        '</div>' +
      '</div>';
    return art;
  }

  function renderExchange(scenario, userText) {
    var section = document.createElement('section');
    section.className = 'exchange';

    var user = document.createElement('article');
    user.className = 'msg user';
    var bubble = document.createElement('div');
    bubble.className = 'bubble';
    bubble.textContent = (userText && userText.trim()) ? userText.trim() : scenario.query;
    user.appendChild(bubble);

    section.appendChild(user);
    section.appendChild(renderAssistant(scenario));
    return section;
  }

  function collapsedExchange(scenario, userText) {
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
        '<span class="prev-caret" aria-hidden="true">▾</span>' +
      '</summary>' +
      '<div class="prev-body"></div>';
    return details;
  }

  function initChat() {
    var thread = document.querySelector('[data-chat-thread]');
    if (!thread) return;

    var form = document.querySelector('[data-chat-form]');
    var input = document.querySelector('[data-chat-input]');
    var newChatBtn = document.querySelector('[data-new-chat]');
    var STORAGE_KEY = 'ragMock.chat.v1';

    var store = null;
    try {
      var raw = window.localStorage.getItem(STORAGE_KEY);
      store = raw ? JSON.parse(raw) : null;
    } catch (e) { store = null; }
    if (!store || !Array.isArray(store.conversations)) {
      store = { activeId: null, conversations: [] };
    }

    function newConversation() {
      return {
        id: 'conv_' + Date.now().toString(36) + Math.random().toString(36).slice(2, 6),
        createdAt: new Date().toISOString(),
        title: 'Nueva conversación',
        exchanges: []
      };
    }

    var activeConv = store.conversations.filter(function (c) { return c.id === store.activeId; })[0];
    if (!activeConv) {
      activeConv = newConversation();
      store.conversations.unshift(activeConv);
      store.activeId = activeConv.id;
    }

    // Fresh browser: seed the demo example. A user-created empty chat stays empty.
    if (!activeConv.exchanges.length && store.conversations.length === 1) {
      activeConv.exchanges.push({ key: 'high', userText: SCENARIOS.high.query });
      activeConv.title = SCENARIOS.high.query;
    }

    function save() {
      try { window.localStorage.setItem(STORAGE_KEY, JSON.stringify(store)); } catch (e) { /* storage unavailable */ }
    }

    function setAll(selector, text) {
      document.querySelectorAll(selector).forEach(function (el) { el.textContent = text; });
    }

    function totals() {
      var t = { tokensIn: 0, tokensOut: 0, cost: 0, calls: 0 };
      activeConv.exchanges.forEach(function (ex) {
        var sc = SCENARIOS[ex.key];
        if (!sc) return;
        t.tokensIn += sc.tokensIn;
        t.tokensOut += sc.tokensOut;
        t.cost += sc.cost;
        t.calls += 1;
      });
      return t;
    }

    function updateCosts() {
      var state = totals();
      setAll('[data-cost-tokens-in]', state.tokensIn.toLocaleString('en-US'));
      setAll('[data-cost-tokens-out]', state.tokensOut.toLocaleString('en-US'));
      setAll('[data-cost-total-tokens]', (state.tokensIn + state.tokensOut).toLocaleString('en-US'));
      setAll('[data-cost-cost]', formatCost(state.cost));
      setAll('[data-cost-calls]', String(state.calls));
    }

    function renderAll() {
      thread.innerHTML = '';
      var count = activeConv.exchanges.length;
      activeConv.exchanges.forEach(function (ex, idx) {
        var scenario = SCENARIOS[ex.key];
        if (!scenario) return;
        var node;
        if (idx < count - 1) {
          // Older consults collapse into a closed dropdown; the newest renders expanded.
          node = collapsedExchange(scenario, ex.userText);
          var body = node.querySelector('.prev-body');
          var fresh = renderExchange(scenario, ex.userText);
          while (fresh.firstChild) body.appendChild(fresh.firstChild);
        } else {
          node = renderExchange(scenario, ex.userText);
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
      save();
      thread.scrollTop = thread.scrollHeight;
    }

    function addExchange(key, userText) {
      var scenario = SCENARIOS[key];
      if (!scenario) return;
      var query = (userText && userText.trim()) ? userText.trim() : scenario.query;
      activeConv.exchanges.push({ key: key, userText: query });
      if (activeConv.exchanges.length === 1) activeConv.title = query;
      renderAll();
    }

    document.querySelectorAll('[data-demo-band]').forEach(function (chip) {
      chip.addEventListener('click', function () {
        var key = chip.getAttribute('data-demo-band');
        addExchange(key);
        if (input) input.focus();
      });
    });

    if (form && input) {
      var cycle = ['mid', 'low', 'high'];
      var nextIndex = 0;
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
        activeConv = newConversation();
        store.conversations.unshift(activeConv);
        store.activeId = activeConv.id;
        save();
        renderAll();
        if (input) input.focus();
      });
    }

    renderAll();
  }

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
        var name = document.createElement('span');
        name.className = 'file-name';
        name.textContent = file.name;
        var size = document.createElement('span');
        size.className = 'file-size';
        size.textContent = file.sizeLabel;
        li.appendChild(name);
        li.appendChild(size);
        fileList.appendChild(li);
      });
      if (ingestBtn) ingestBtn.disabled = files.length === 0 || running;
    }

    function addFiles(list) {
      Array.prototype.forEach.call(list, function (file) {
        files.push({ name: file.name, sizeLabel: file.sizeLabel || formatBytes(file.size || 0) });
      });
      renderFiles();
    }

    if (browseBtn && fileInput) {
      browseBtn.addEventListener('click', function (event) {
        event.stopPropagation();
        fileInput.click();
      });
    }
    if (fileInput) {
      fileInput.addEventListener('change', function () {
        addFiles(fileInput.files);
        fileInput.value = '';
      });
    }
    if (demoBtn) {
      demoBtn.addEventListener('click', function (event) {
        event.stopPropagation();
        addFiles([{ name: 'arancel_mx.duckdb', sizeLabel: '39.1 MB' }]);
      });
    }
    dropzone.addEventListener('click', function (event) {
      if (event.target.closest('button')) return;
      if (fileInput) fileInput.click();
    });
    ['dragenter', 'dragover'].forEach(function (evt) {
      dropzone.addEventListener(evt, function (event) {
        event.preventDefault();
        dropzone.classList.add('is-drag');
      });
    });
    ['dragleave', 'drop'].forEach(function (evt) {
      dropzone.addEventListener(evt, function (event) {
        event.preventDefault();
        dropzone.classList.remove('is-drag');
      });
    });
    dropzone.addEventListener('drop', function (event) {
      if (event.dataTransfer && event.dataTransfer.files) addFiles(event.dataTransfer.files);
    });

    var REPORT = {
      replace: { rows: '26,648', chunks: '36,421', quarantined: '0', duration: '42.8 s', mode: 'Reemplazar snapshot' },
      append: { rows: '3', chunks: '148', quarantined: '0', duration: '1.9 s', mode: 'Añadir documentos' }
    };

    function setReport(report) {
      if (!reportEl) return;
      var map = {
        '[data-report-rows]': report.rows,
        '[data-report-chunks]': report.chunks,
        '[data-report-quarantined]': report.quarantined,
        '[data-report-duration]': report.duration
      };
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
      var hh = String(stamp.getHours()).padStart(2, '0');
      var mm = String(stamp.getMinutes()).padStart(2, '0');
      row.innerHTML =
        '<td>run_' + Date.now().toString(36).toUpperCase() + '</td>' +
        '<td>' + esc(report.mode) + '</td>' +
        '<td><span class="state ok">Completada</span></td>' +
        '<td>' + esc(report.rows) + '</td>' +
        '<td>' + esc(report.chunks) + '</td>' +
        '<td>hoy ' + hh + ':' + mm + '</td>';
      runsBody.insertBefore(row, runsBody.firstChild);
    }

    function runIngest() {
      if (running || files.length === 0) return;
      running = true;
      if (ingestBtn) ingestBtn.disabled = true;
      if (reportEl) reportEl.hidden = true;
      stages.forEach(function (stage) { stage.classList.remove('is-done'); });
      if (progressEl) progressEl.style.width = '0%';
      if (statusEl) {
        statusEl.textContent = 'En cola…';
        statusEl.setAttribute('data-state', 'queued');
      }

      var modeKey = currentMode();
      var total = stages.length;
      var step = 0;

      window.setTimeout(function () {
        if (statusEl) {
          statusEl.textContent = 'Ejecutando ingesta…';
          statusEl.setAttribute('data-state', 'running');
        }
        var timer = window.setInterval(function () {
          if (step < total) {
            stages[step].classList.add('is-done');
            step += 1;
            if (progressEl) progressEl.style.width = Math.round((step / total) * 100) + '%';
          } else {
            window.clearInterval(timer);
            if (progressEl) progressEl.style.width = '100%';
            if (statusEl) {
              statusEl.textContent = 'Ingesta completada · snapshot disponible';
              statusEl.setAttribute('data-state', 'completed');
            }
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

  function initTabs() {
    var tabs = Array.prototype.slice.call(document.querySelectorAll('[data-tab]'));
    var panels = Array.prototype.slice.call(document.querySelectorAll('[data-panel]'));
    if (!tabs.length) return;

    function activate(key, focus) {
      tabs.forEach(function (tab) {
        var active = tab.getAttribute('data-tab') === key;
        tab.classList.toggle('is-active', active);
        tab.setAttribute('aria-selected', active ? 'true' : 'false');
        if (active && focus) tab.focus();
      });
      panels.forEach(function (panel) {
        var active = panel.getAttribute('data-panel') === key;
        panel.classList.toggle('is-active', active);
        panel.hidden = !active;
      });
    }

    tabs.forEach(function (tab) {
      tab.addEventListener('click', function () {
        activate(tab.getAttribute('data-tab'), false);
      });
      tab.addEventListener('keydown', function (event) {
        var idx = tabs.indexOf(tab);
        if (event.key === 'ArrowRight' || event.key === 'ArrowLeft') {
          event.preventDefault();
          var next = (idx + (event.key === 'ArrowRight' ? 1 : tabs.length - 1)) % tabs.length;
          activate(tabs[next].getAttribute('data-tab'), true);
        }
      });
    });
  }

  document.addEventListener('DOMContentLoaded', function () {
    initTabs();
    initChat();
    initAdmin();
  });

  window.RAGMock = { bandFor: bandFor, scenarios: SCENARIOS };
})();
