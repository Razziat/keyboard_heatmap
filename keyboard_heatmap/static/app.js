const state = {
  layout: null,
  stats: null,
  transitions: null,
  layoutRecommendations: null,
  layoutFilter: "active",
  activeLayout: "unknown",
  heatmapMode: "keys",
  selectedKey: null,
  transitionDetailed: false,
  capturingKey: false,
  showValues: true,
  activePanel: "transitions",
  refreshing: false,
  lastUpdated: null,
};

const eventCodeToPhysicalCode = {
  Escape: "1",
  F1: "59",
  F2: "60",
  F3: "61",
  F4: "62",
  F5: "63",
  F6: "64",
  F7: "65",
  F8: "66",
  F9: "67",
  F10: "68",
  F11: "87",
  F12: "88",
  Backquote: "41",
  Digit1: "2",
  Digit2: "3",
  Digit3: "4",
  Digit4: "5",
  Digit5: "6",
  Digit6: "7",
  Digit7: "8",
  Digit8: "9",
  Digit9: "10",
  Digit0: "11",
  Minus: "12",
  Equal: "13",
  Backspace: "14",
  Tab: "15",
  KeyQ: "16",
  KeyW: "17",
  KeyE: "18",
  KeyR: "19",
  KeyT: "20",
  KeyY: "21",
  KeyU: "22",
  KeyI: "23",
  KeyO: "24",
  KeyP: "25",
  BracketLeft: "26",
  BracketRight: "27",
  Backslash: "43",
  CapsLock: "58",
  KeyA: "30",
  KeyS: "31",
  KeyD: "32",
  KeyF: "33",
  KeyG: "34",
  KeyH: "35",
  KeyJ: "36",
  KeyK: "37",
  KeyL: "38",
  Semicolon: "39",
  Quote: "40",
  Enter: "28",
  ShiftLeft: "42",
  ShiftRight: "54",
  KeyZ: "44",
  KeyX: "45",
  KeyC: "46",
  KeyV: "47",
  KeyB: "48",
  KeyN: "49",
  KeyM: "50",
  Comma: "51",
  Period: "52",
  Slash: "53",
  ControlLeft: "29",
  MetaLeft: "E91",
  AltLeft: "56",
  Space: "57",
  AltRight: "E56",
  ContextMenu: "E93",
  ControlRight: "E29",
};

const heatStops = [
  { ratio: 0, color: [37, 99, 235] },
  { ratio: 0.25, color: [34, 211, 238] },
  { ratio: 0.5, color: [34, 197, 94] },
  { ratio: 0.7, color: [250, 204, 21] },
  { ratio: 0.85, color: [249, 115, 22] },
  { ratio: 1, color: [220, 38, 38] },
];

const zoneHeatStops = [
  { ratio: 0, color: [37, 99, 235] },
  { ratio: 0.25, color: [34, 197, 94] },
  { ratio: 0.5, color: [250, 204, 21] },
  { ratio: 0.75, color: [249, 115, 22] },
  { ratio: 1, color: [220, 38, 38] },
];

const keyboardLayoutLabels = {
  "00000409": "Anglais (Etats-Unis)",
  "0000040C": "Francais (France)",
  "linux:us": "Anglais (Etats-Unis)",
  "linux:fr": "Francais (France)",
};

const handZones = [
  {
    label: "Main gauche",
    codes: new Set(["1", "59", "60", "61", "62", "41", "2", "3", "4", "5", "6", "15", "16", "17", "18", "19", "20", "58", "30", "31", "32", "33", "34", "42", "44", "45", "46", "47", "48", "29", "E91", "56"]),
  },
  {
    label: "Main droite",
    codes: new Set(["63", "64", "65", "66", "67", "68", "87", "88", "7", "8", "9", "10", "11", "12", "13", "14", "21", "22", "23", "24", "25", "26", "27", "43", "35", "36", "37", "38", "39", "40", "28", "49", "50", "51", "52", "53", "54", "E56", "E93", "E29"]),
  },
  { label: "Pouces", codes: new Set(["57"]) },
];

function byId(id) {
  return document.getElementById(id);
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  if (!response.ok) {
    throw new Error(`${response.status} ${response.statusText}`);
  }
  return response.json();
}

async function init() {
  const [layout, observed] = await Promise.all([
    api("/api/layouts/current"),
    api("/api/layouts/observed"),
  ]);
  state.layout = layout;
  state.activeLayout = observed.active || "unknown";
  bindInterface();
  renderActiveLayout();

  const query = new URLSearchParams(window.location.search);
  const requestedKey = query.get("key");
  if (requestedKey && layoutKeyCodes().includes(requestedKey)) {
    state.selectedKey = requestedKey;
    state.transitionDetailed = true;
  }
  if (query.get("inspect") === "1") {
    setInspectionMode(true);
  }
  if (["transitions", "layouts", "rankings", "actions"].includes(query.get("panel"))) {
    switchPanel(query.get("panel"));
  }

  await Promise.all([refresh(), refreshLayoutRecommendations()]);
  window.setInterval(safeRefresh, 5000);
  window.setInterval(refreshLayoutRecommendations, 60000);
}

async function safeRefresh() {
  try {
    await refresh();
  } catch (error) {
    showRefreshError(error);
  }
}

async function refresh() {
  if (state.refreshing) {
    return;
  }
  state.refreshing = true;
  byId("refresh").classList.add("loading");
  try {
    await refreshObservedLayouts();
    const layoutParam = encodeURIComponent(state.layoutFilter);
    const stats = await api(`/api/stats?layout=${layoutParam}`);
    state.stats = stats;
    await refreshTransitions();
    renderSummary();
    await renderCollectorStatus();
    renderKeyboard();
    renderLists();
    renderTransitions();
    state.lastUpdated = new Date();
    renderLastUpdated();
    byId("app-error").textContent = "";
  } finally {
    state.refreshing = false;
    byId("refresh").classList.remove("loading");
  }
}

async function refreshTransitions() {
  const layoutParam = encodeURIComponent(state.layoutFilter);
  if (!state.transitionDetailed) {
    state.transitions = await api(`/api/transitions?layout=${layoutParam}`);
    state.selectedKey = null;
    return;
  }

  if (state.selectedKey) {
    state.transitions = await api(
      `/api/transitions?layout=${layoutParam}&from=${encodeURIComponent(state.selectedKey)}`,
    );
    return;
  }

  state.transitions = null;
}

async function renderCollectorStatus() {
  const status = byId("collector-status");
  const dot = byId("collector-dot");
  dot.className = "status-dot";
  try {
    const collector = await api("/api/collector-status");
    renderSystemInfo(collector.system_info);
    if (collector.active_layout && collector.active_layout !== state.activeLayout) {
      state.activeLayout = collector.active_layout;
      renderActiveLayout();
    }
    if (!collector.enabled) {
      status.textContent = "Collector desactive";
    } else if (collector.running) {
      const runtime = collector.runtime === "wsl" ? "Windows via WSL" : collector.runtime;
      status.textContent = `Collecte ${runtime} active`;
      dot.classList.add("ok");
    } else {
      const detail = collector.exit_code === null ? "" : ` (code ${collector.exit_code})`;
      status.textContent = `Collector arrete${detail}`;
      dot.classList.add("error");
    }
  } catch (error) {
    status.textContent = "Statut indisponible";
    dot.classList.add("stale");
  }
}

function renderSystemInfo(info) {
  const target = byId("system-info");
  if (!info || Object.keys(info).length === 0) {
    target.textContent = "Materiel en attente de detection...";
    return;
  }

  const manufacturer = info.manufacturer || "";
  const model = info.model || "";
  const device = model.toLowerCase().startsWith(manufacturer.toLowerCase())
    ? model
    : [manufacturer, model].filter(Boolean).join(" ");
  const layout = layoutDisplayName(info.keyboard_layout_id);
  const layoutDetail = layout ? ` | Clavier : ${layout}` : "";
  target.textContent = [device, info.platform, layoutDetail.replace(/^ \| /, "")]
    .filter(Boolean)
    .join(" | ");
}

async function refreshObservedLayouts() {
  const observed = await api("/api/layouts/observed");
  const previousActive = state.activeLayout;
  state.activeLayout = observed.active || "unknown";
  renderActiveLayout();
  if (previousActive !== state.activeLayout && state.layoutFilter === "active") {
    state.layout = await api("/api/layouts/current");
    state.selectedKey = null;
    state.transitionDetailed = false;
  }
}

function renderActiveLayout() {
  byId("active-layout-badge").textContent = layoutDisplayName(state.activeLayout);
}

function layoutDisplayName(layoutId) {
  if (!layoutId || layoutId === "unknown") {
    return "Disposition inconnue";
  }
  if (keyboardLayoutLabels[layoutId]) {
    return keyboardLayoutLabels[layoutId];
  }
  const windowsId = layoutId.toLowerCase();
  if (/^[0-9a-f]{8}$/.test(windowsId)) {
    if (windowsId.endsWith("0409")) return "Anglais (Etats-Unis)";
    if (windowsId.endsWith("040c")) return "Francais (France)";
  }
  if (layoutId.startsWith("linux:")) {
    const value = layoutId.slice(6);
    if (value.startsWith("us") || value.startsWith("english")) return "Anglais (Etats-Unis)";
    if (value.startsWith("fr") || value.startsWith("french")) return "Francais (France)";
    return value.replaceAll("-", " ");
  }
  return layoutId;
}

function renderLastUpdated() {
  const target = byId("last-updated");
  if (!state.lastUpdated) {
    target.textContent = "Derniere actualisation : --";
    return;
  }
  target.textContent = `Actualise a ${state.lastUpdated.toLocaleTimeString("fr-FR", {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  })}`;
}

function showRefreshError(error) {
  byId("app-error").textContent = `Actualisation impossible. Les dernieres donnees restent affichees. (${error.message})`;
  byId("collector-status").textContent = "Donnees locales en attente";
  byId("collector-dot").className = "status-dot stale";
}

function renderSummary() {
  const { summary } = state.stats;
  byId("total-events").textContent = formatNumber(summary.total_events);
  byId("distinct-keys").textContent = formatNumber(summary.distinct_keys);
  byId("distinct-chars").textContent = formatNumber(summary.distinct_chars);
  byId("layout-label").textContent = state.layout.name || state.layout.id || "Clavier";
}

function renderKeyboard() {
  const keyboard = byId("keyboard");
  keyboard.innerHTML = "";
  keyboard.setAttribute("aria-label", `Heatmap clavier ${state.layout.name || state.layout.id}`);
  const heat = currentHeatValues();
  byId("keyboard-shell").classList.toggle("zone-mode", state.heatmapMode === "zones");

  state.layout.rows.forEach((row) => {
    const rowElement = document.createElement("div");
    rowElement.className = "keyboard-row";
    if (row.variant === "function") {
      rowElement.classList.add("function-row");
    }
    row.keys.forEach((key) => {
      if (key.spacer) {
        const spacer = document.createElement("span");
        spacer.className = "key-spacer";
        spacer.style.flex = `${key.width || 0.5} 1 0`;
        rowElement.appendChild(spacer);
        return;
      }

      const value = heat.values.get(key.code) || heat.values.get(`E${key.code}`) || 0;
      const ratio = heat.max ? value / heat.max : 0;
      const keyElement = document.createElement("button");
      keyElement.type = "button";
      keyElement.className = isSelectedCode(key.code) ? "key selected" : "key";
      keyElement.dataset.code = key.code;
      keyElement.style.flex = `${key.width || 1} 1 0`;
      keyElement.style.background =
        state.heatmapMode === "keys" ? heatColor(value, heat.max) : "rgba(255, 255, 255, 0.86)";
      keyElement.style.color = ratio >= 0.82 ? "white" : "";
      keyElement.title = heat.titleFor(key, value);
      keyElement.setAttribute("aria-label", heat.titleFor(key, value));
      keyElement.innerHTML = `
        <span class="key-label">${escapeHtml(key.label)}</span>
        <span class="key-count">${state.showValues ? heat.valueLabel(value) : ""}</span>
      `;
      keyElement.addEventListener("click", () => selectKey(key.code));
      rowElement.appendChild(keyElement);
    });
    keyboard.appendChild(rowElement);
  });

  updateHeatmapCaption();
  updateSelectionToolbar();
  window.requestAnimationFrame(() => {
    renderZoneHeatmap(heat.values, heat.max);
    fitKeyboardToContainer();
  });
}

function isSelectedCode(code) {
  return state.selectedKey === code || state.selectedKey === `E${code}`;
}

async function selectKey(code) {
  state.transitionDetailed = true;
  state.capturingKey = false;
  state.selectedKey = code;
  switchPanel("transitions", false);
  await safeRefresh();
}

function currentHeatValues() {
  if (state.selectedKey && state.transitions) {
    const values = new Map(
      state.transitions.transitions.map((item) => [item.to_physical_code, item.probability]),
    );
    const max = Math.max(...values.values(), 0);
    return {
      values,
      max,
      valueLabel: (value) => (value ? `${Math.round(value * 100)}%` : ""),
      titleFor: (key, value) => {
        if (isSelectedCode(key.code)) {
          return `${key.label}: touche source N+1`;
        }
        return value ? `${key.label}: ${formatPercent(value)} apres la touche selectionnee` : key.label;
      },
    };
  }

  const values = new Map(state.stats.keys.map((item) => [item.physical_code, item.total]));
  const max = Math.max(...state.stats.keys.map((item) => item.total), 1);
  return {
    values,
    max,
    valueLabel: (value) => (value ? formatNumber(value) : ""),
    titleFor: (key, value) => `${key.label}: ${formatNumber(value)} frappes`,
  };
}

function updateHeatmapCaption() {
  const caption = byId("heatmap-caption");
  if (state.selectedKey) {
    caption.textContent = `Probabilite de la touche suivante apres ${layoutKeyLabel(state.selectedKey)}.`;
    return;
  }
  caption.textContent =
    state.heatmapMode === "zones"
      ? "Zones continues : du bleu froid au rouge chaud selon la frequence."
      : "Chaque touche est coloree du bleu au rouge selon sa frequence.";
}

function renderZoneHeatmap(values, max) {
  const canvas = byId("heatmap-canvas");
  if (state.heatmapMode !== "zones") {
    canvas.hidden = true;
    return;
  }

  const keyboard = byId("keyboard");
  const width = keyboard.offsetWidth;
  const height = keyboard.offsetHeight;
  if (!width || !height) {
    return;
  }

  canvas.hidden = false;
  const pixelRatio = Math.min(window.devicePixelRatio || 1, 2);
  canvas.style.width = `${width}px`;
  canvas.style.height = `${height}px`;
  canvas.width = Math.ceil(width * pixelRatio);
  canvas.height = Math.ceil(height * pixelRatio);

  const context = canvas.getContext("2d");
  context.setTransform(pixelRatio, 0, 0, pixelRatio, 0, 0);
  context.clearRect(0, 0, width, height);

  const usedValues = [...values.values()].filter((value) => value > 0);
  const minUsed = usedValues.length ? Math.min(...usedValues) : 0;
  const maxUsed = usedValues.length ? Math.max(...usedValues) : 0;

  const heatPoints = [...keyboard.querySelectorAll(".key")]
    .map((keyElement) => {
      const value = values.get(keyElement.dataset.code) || values.get(`E${keyElement.dataset.code}`) || 0;
      const localRatio = maxUsed === minUsed ? 1 : (value - minUsed) / (maxUsed - minUsed);
      return { keyElement, value, localRatio };
    })
    .filter((point) => point.value > 0 && max > 0)
    .sort((left, right) => left.localRatio - right.localRatio);

  heatPoints.forEach(({ keyElement, localRatio }) => {
    const color = interpolateHeatColor(localRatio, zoneHeatStops);
    const x = keyElement.offsetLeft + keyElement.offsetWidth / 2;
    const y = keyElement.offsetTop + keyElement.offsetHeight / 2;
    const radius = keyElement.offsetHeight * 2.4;
    const alpha = 0.58 + localRatio * 0.26;
    const gradient = context.createRadialGradient(x, y, 0, x, y, radius);
    gradient.addColorStop(0, `rgba(${color[0]}, ${color[1]}, ${color[2]}, ${alpha})`);
    gradient.addColorStop(0.42, `rgba(${color[0]}, ${color[1]}, ${color[2]}, ${alpha * 0.46})`);
    gradient.addColorStop(1, `rgba(${color[0]}, ${color[1]}, ${color[2]}, 0)`);
    context.fillStyle = gradient;
    context.fillRect(x - radius, y - radius, radius * 2, radius * 2);
  });
}

function heatColor(count, max) {
  if (!count) {
    return "rgb(248, 250, 252)";
  }
  const ratio = Math.min(1, count / max);
  const color = interpolateHeatColor(ratio);
  return `rgb(${color[0]}, ${color[1]}, ${color[2]})`;
}

function interpolateHeatColor(ratio, stops = heatStops) {
  let lower = stops[0];
  let upper = stops[stops.length - 1];
  for (let index = 1; index < stops.length; index += 1) {
    if (ratio <= stops[index].ratio) {
      lower = stops[index - 1];
      upper = stops[index];
      break;
    }
  }
  const span = upper.ratio - lower.ratio || 1;
  const localRatio = (ratio - lower.ratio) / span;
  return lower.color.map((channel, index) => {
    return Math.round(channel + (upper.color[index] - channel) * localRatio);
  });
}

function renderLists() {
  const charRenderer = (item) => {
    const label = item.char === " " ? "Espace" : item.char;
    return `<strong>${escapeHtml(label)}</strong><span>${formatNumber(item.total)}</span>`;
  };
  const chordRenderer = (item) => {
    return `<strong>${escapeHtml(item.chord)}</strong><span>${formatNumber(item.total)}</span>`;
  };

  renderList("top-chars", state.stats.chars, charRenderer);
  renderList("ranking-chars", state.stats.chars, charRenderer);
  renderList("top-chords", state.stats.chords, chordRenderer);
  renderList("ranking-chords", state.stats.chords, chordRenderer);
  renderRecommendations("recommendations", state.stats.recommendations);
  renderRecommendations("recommendations-preview", state.stats.recommendations);
  renderZoneSummary();
}

async function refreshLayoutRecommendations() {
  const button = byId("recalculate-layouts");
  const status = byId("layout-model-status");
  button.disabled = true;
  status.textContent = "Calcul local des dispositions...";
  try {
    const layoutParam = encodeURIComponent(state.layoutFilter);
    state.layoutRecommendations = await api(`/api/layout-recommendations?layout=${layoutParam}`);
    renderLayoutRecommendations();
  } catch (error) {
    status.textContent = `Calcul indisponible : ${error.message}`;
  } finally {
    button.disabled = false;
  }
}

function renderLayoutRecommendations() {
  const data = state.layoutRecommendations;
  if (!data) {
    return;
  }

  const status = byId("layout-model-status");
  const sample = data.sample;
  if (data.status === "ready") {
    status.textContent = `${formatNumber(sample.character_events)} caracteres, ${formatNumber(sample.timing_events)} latences et ${formatNumber(sample.correction_events)} corrections analyses.`;
  } else {
    const characterProgress = sample.character_events / sample.minimum_character_events;
    const timingProgress = sample.timing_events / sample.minimum_timing_events;
    const correctionProgress = sample.correction_events / sample.minimum_corrections;
    const progress = Math.round(Math.min(1, characterProgress, timingProgress, correctionProgress) * 100);
    status.innerHTML = `
      Resultats provisoires : ${formatNumber(sample.character_events)} / ${formatNumber(sample.minimum_character_events)} caracteres,
      ${formatNumber(sample.timing_events)} / ${formatNumber(sample.minimum_timing_events)} latences,
      ${formatNumber(sample.correction_events)} / ${formatNumber(sample.minimum_corrections)} corrections.
      <span class="model-progress" aria-label="Progression des donnees ${progress} %"><i style="--value: ${progress}%"></i></span>
    `;
  }

  byId("layout-results").innerHTML = [
    renderLayoutResult(data.custom, "Proposition principale", true),
    renderLayoutResult(data.existing, "Alternative existante", false),
  ].join("");
  const latencyMode = data.method.latency_model === "trained" ? "vitesse entrainee" : "vitesse heuristique";
  const errorMode = data.method.error_model === "trained" ? "erreurs entrainees" : "erreurs heuristiques";
  byId("layout-method-note").textContent = `${data.method.name} | ${latencyMode} | ${errorMode}. ${data.method.caveat}`;
}

function renderLayoutResult(layout, kind, featured) {
  const gain = layout.speed_gain_percent;
  const gainLabel = gain > 0
    ? `+${formatDecimal(gain)} % vitesse`
    : gain < 0
      ? `${formatDecimal(Math.abs(gain))} % plus lent`
      : "Reference actuelle";
  const directSymbols = layout.direct_symbols?.length
    ? `<p><strong>Acces direct :</strong> ${layout.direct_symbols.slice(0, 16).map(escapeHtml).join(" ")}</p>`
    : "";
  const altgrDetail = layout.altgr_symbols?.length
    ? `<span>AltGr <strong>${formatNumber(layout.altgr_symbols.length)} symboles</strong></span>`
    : "";
  return `
    <article class="layout-result${featured ? " featured" : ""}">
      <div class="layout-result-heading">
        <div>
          <span class="layout-kind">${escapeHtml(kind)}</span>
          <h3>${escapeHtml(layout.name)}</h3>
        </div>
        <span class="layout-gain">${escapeHtml(gainLabel)}</span>
      </div>
      <p>${escapeHtml(layout.description)}</p>
      ${directSymbols}
      <div class="mini-layout" aria-label="Apercu de la disposition ${escapeHtml(layout.name)}">
        ${layout.rows.map((row, index) => renderMiniLayoutRow(row, layout.shift_rows?.[index] || [])).join("")}
      </div>
      <div class="layout-result-metrics">
        <span>Vitesse <strong>${formatDecimal(layout.estimated_wpm)} mots/min</strong></span>
        <span>Erreurs <strong>${formatDecimal(layout.estimated_error_percent, 2)} %</strong></span>
        <span>Reduction <strong>${formatDecimal(layout.error_reduction_percent)} %</strong></span>
        <span>Couverture <strong>${formatDecimal(layout.coverage_percent)} %</strong></span>
        ${altgrDetail}
      </div>
    </article>
  `;
}

function renderMiniLayoutRow(row, shiftRow) {
  return `
    <div class="mini-layout-row" style="--columns: ${row.length}">
      ${row.map((key, index) => `
        <span class="mini-key">
          <small>${escapeHtml(shiftRow[index] || "")}</small>
          <strong>${escapeHtml(key)}</strong>
        </span>
      `).join("")}
    </div>
  `;
}

function renderZoneSummary() {
  const totals = new Map(state.stats.keys.map((item) => [item.physical_code, item.total]));
  const rows = handZones.map((zone) => {
    const total = [...zone.codes].reduce((sum, code) => sum + (totals.get(code) || 0), 0);
    return { label: zone.label, total };
  });
  const grandTotal = rows.reduce((sum, row) => sum + row.total, 0) || 1;
  const container = byId("zone-summary");
  container.innerHTML = rows
    .map((row) => {
      const ratio = row.total / grandTotal;
      return `
        <li>
          <span>${escapeHtml(row.label)}</span>
          <span class="zone-bar"><i style="--value: ${Math.round(ratio * 100)}%"></i></span>
          <strong>${formatPercent(ratio)}</strong>
        </li>
      `;
    })
    .join("");
}

function renderRecommendations(id, rows) {
  const container = byId(id);
  container.innerHTML = "";
  if (!rows.length) {
    container.innerHTML = '<li class="empty">Pas encore de recommandations.</li>';
    return;
  }
  rows.forEach((row, index) => {
    const item = document.createElement("li");
    item.className = index < 2 ? "priority-high" : index < 4 ? "priority-medium" : "priority-low";
    item.innerHTML = `<strong>${escapeHtml(row.title)}</strong><span>${escapeHtml(row.detail)}</span>`;
    container.appendChild(item);
  });
}

function renderTransitions() {
  const help = byId("transition-help");
  const toggle = byId("toggle-transition-detail");
  const picker = byId("transition-picker");
  toggle.textContent = state.transitionDetailed ? "Vue resume" : "Vue detaillee";
  picker.hidden = !state.transitionDetailed;

  if (!state.transitionDetailed) {
    const groups = state.transitions?.by_from || [];
    const total = state.stats.transition_summary?.total_transitions || 0;
    help.textContent = groups.length
      ? `${formatNumber(total)} transitions agregees. Top 10 des combos les plus realises.`
      : "Pas encore assez de transitions N+1.";
    renderTransitionSummary(groups.slice(0, 10));
    return;
  }

  renderKeyPicker();
  if (!state.selectedKey) {
    help.textContent = state.capturingKey
      ? "Appuie sur la touche a analyser."
      : "Choisis une touche ou touche-la sur le clavier pour afficher son top 10.";
    renderProbabilityRows([]);
    return;
  }

  const selected = layoutKeyLabel(state.selectedKey);
  const rows = state.transitions?.transitions || [];
  help.textContent = rows.length
    ? `Touches les plus probables juste apres ${selected}.`
    : `Pas encore assez de transitions apres ${selected}.`;
  renderProbabilityRows(
    rows.slice(0, 10).map((item) => ({
      label: layoutKeyLabel(item.to_physical_code, item.to_key_name),
      probability: item.probability,
      total: item.total,
    })),
  );
}

function renderTransitionSummary(groups) {
  const rows = groups.flatMap((group) => {
    const best = group.next[0];
    if (!best) {
      return [];
    }
    const sourceLabel = layoutKeyLabel(group.from_physical_code, group.from_key_name);
    const nextLabel = layoutKeyLabel(best.to_physical_code, best.to_key_name);
    return [{
      label: `${sourceLabel} -> ${nextLabel}`,
      probability: best.probability,
      total: best.total,
    }];
  });
  renderProbabilityRows(rows);
}

function renderProbabilityRows(rows) {
  const container = byId("next-keys");
  container.innerHTML = "";
  if (!rows.length) {
    const empty = document.createElement("li");
    empty.className = "empty";
    empty.textContent = "Pas encore de donnees.";
    container.appendChild(empty);
    return;
  }

  rows.forEach((row) => {
    const item = document.createElement("li");
    const probability = Math.max(0, Math.min(1, row.probability || 0));
    item.innerHTML = `
      <span class="transition-label">${escapeHtml(row.label)}</span>
      <span class="probability-bar"><i style="--value: ${Math.round(probability * 100)}%"></i></span>
      <span class="transition-value">${formatPercent(probability)}<br>${formatNumber(row.total)}</span>
    `;
    container.appendChild(item);
  });
}

function renderKeyPicker() {
  const button = byId("capture-key");
  const label = byId("selected-key-label");
  button.textContent = state.capturingKey ? "Appuie sur une touche..." : "Choisir une touche";
  button.classList.toggle("listening", state.capturingKey);
  label.textContent = state.selectedKey
    ? `Touche : ${layoutKeyLabel(state.selectedKey)}`
    : "Aucune touche choisie";
}

function renderList(id, rows, renderRow) {
  const container = byId(id);
  container.innerHTML = "";
  if (!rows.length) {
    const empty = document.createElement("li");
    empty.className = "empty";
    empty.textContent = "Pas encore de donnees.";
    container.appendChild(empty);
    return;
  }
  rows.slice(0, 10).forEach((row) => {
    const item = document.createElement("li");
    item.innerHTML = renderRow(row);
    container.appendChild(item);
  });
}

function switchPanel(panel, scrollIntoView = false) {
  state.activePanel = panel;
  const url = new URL(window.location.href);
  if (panel === "transitions") {
    url.searchParams.delete("panel");
  } else {
    url.searchParams.set("panel", panel);
  }
  window.history.replaceState({}, "", url);
  document.querySelectorAll(".rail-tabs [data-panel]").forEach((button) => {
    const active = button.dataset.panel === panel;
    button.classList.toggle("active", active);
    button.setAttribute("aria-selected", String(active));
  });
  document.querySelectorAll("[data-panel-content]").forEach((content) => {
    const active = content.dataset.panelContent === panel;
    content.hidden = !active;
    content.classList.toggle("active", active);
  });
  document.querySelectorAll(".mobile-nav button").forEach((button) => button.classList.remove("active"));
  const mobileTarget = panel === "layouts"
    ? document.querySelector("[data-open-layouts]")
    : document.querySelector('[data-scroll-target="analysis"]');
  mobileTarget?.classList.add("active");
  if (scrollIntoView && window.matchMedia("(max-width: 760px)").matches) {
    byId("analysis").scrollIntoView({ behavior: "smooth", block: "start" });
  }
}

function updateSelectionToolbar() {
  const toolbar = byId("selection-toolbar");
  toolbar.hidden = !state.selectedKey;
  if (state.selectedKey) {
    byId("selection-label").textContent = layoutKeyLabel(state.selectedKey);
  }
}

function stepSelectedKey(direction) {
  const codes = layoutKeyCodes();
  if (!codes.length) {
    return;
  }
  const index = Math.max(0, codes.findIndex((code) => isSelectedCode(code)));
  const nextIndex = (index + direction + codes.length) % codes.length;
  selectKey(codes[nextIndex]);
}

function layoutKeyCodes() {
  return state.layout.rows.flatMap((row) => row.keys.filter((key) => !key.spacer).map((key) => key.code));
}

function clearSelection() {
  state.selectedKey = null;
  state.capturingKey = false;
  state.transitionDetailed = false;
  state.transitions = null;
  safeRefresh();
}

function chooseKeyFromEvent(event) {
  const physicalCode = eventCodeToPhysicalCode[event.code];
  if (!physicalCode) {
    byId("selected-key-label").textContent = `Touche non mappee : ${event.code}`;
    return;
  }
  state.capturingKey = false;
  state.selectedKey = physicalCode;
  safeRefresh();
}

function fitKeyboardToContainer() {
  const shell = byId("keyboard-shell");
  const stage = byId("keyboard-stage");
  const keyboard = byId("keyboard");
  const mobile = window.matchMedia("(max-width: 760px)").matches;
  const focusMode = document.body.classList.contains("keyboard-focus-mode");

  stage.style.transform = "";
  stage.style.marginLeft = "";
  shell.style.height = "";
  if (!mobile && !focusMode) {
    stage.style.width = "";
    return;
  }

  const baseWidth = keyboard.offsetWidth;
  const baseHeight = keyboard.offsetHeight;
  const horizontalPadding = focusMode ? 12 : 20;
  const widthScale = (shell.clientWidth - horizontalPadding) / baseWidth;
  const heightScale = focusMode && shell.clientHeight
    ? (shell.clientHeight - 12) / baseHeight
    : 1;
  const scale = Math.min(1, widthScale, heightScale);
  const renderedWidth = baseWidth * scale;

  stage.style.width = `${baseWidth}px`;
  stage.style.transform = `scale(${scale})`;
  stage.style.marginLeft = `${Math.max(0, (shell.clientWidth - horizontalPadding - renderedWidth) / 2)}px`;
  if (!focusMode) {
    shell.style.height = `${Math.ceil(baseHeight * scale + 20)}px`;
  }
}

function setInspectionMode(enabled) {
  document.body.classList.toggle("keyboard-focus-mode", enabled);
  window.requestAnimationFrame(fitKeyboardToContainer);
}

function formatNumber(value) {
  return new Intl.NumberFormat("fr-FR").format(value || 0);
}

function formatPercent(value) {
  return new Intl.NumberFormat("fr-FR", {
    maximumFractionDigits: 1,
    style: "percent",
  }).format(value || 0);
}

function formatDecimal(value, maximumFractionDigits = 1) {
  return new Intl.NumberFormat("fr-FR", { maximumFractionDigits }).format(value || 0);
}

function layoutKeyLabel(code, fallback = code) {
  for (const row of state.layout.rows) {
    const key = row.keys.find((item) => item.code === code);
    if (key) {
      return key.label.replace(/\n/g, " / ");
    }
  }
  if (code?.startsWith("E")) {
    const withoutExtended = code.slice(1);
    for (const row of state.layout.rows) {
      const key = row.keys.find((item) => item.code === withoutExtended);
      if (key) {
        return key.label.replace(/\n/g, " / ");
      }
    }
  }
  return fallback;
}

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function bindInterface() {
  byId("refresh").addEventListener("click", safeRefresh);
  byId("mode-keys").addEventListener("click", () => setHeatmapMode("keys"));
  byId("mode-zones").addEventListener("click", () => setHeatmapMode("zones"));
  byId("show-values").addEventListener("change", (event) => {
    state.showValues = event.target.checked;
    renderKeyboard();
  });
  byId("toggle-transition-detail").addEventListener("click", async () => {
    state.transitionDetailed = !state.transitionDetailed;
    state.capturingKey = false;
    if (!state.transitionDetailed) {
      state.selectedKey = null;
    }
    state.transitions = null;
    await safeRefresh();
  });
  byId("capture-key").addEventListener("click", () => {
    state.capturingKey = true;
    renderTransitions();
  });
  byId("previous-key").addEventListener("click", () => stepSelectedKey(-1));
  byId("next-key").addEventListener("click", () => stepSelectedKey(1));
  byId("clear-selection").addEventListener("click", clearSelection);
  byId("inspect-keyboard").addEventListener("click", () => setInspectionMode(true));
  byId("close-inspection").addEventListener("click", () => setInspectionMode(false));

  document.querySelectorAll(".rail-tabs [data-panel]").forEach((button) => {
    button.addEventListener("click", () => switchPanel(button.dataset.panel));
  });
  document.querySelectorAll("[data-open-panel]").forEach((button) => {
    button.addEventListener("click", () => switchPanel(button.dataset.openPanel, true));
  });
  document.querySelectorAll("[data-scroll-target]").forEach((button) => {
    button.addEventListener("click", () => {
      document.querySelectorAll(".mobile-nav button").forEach((item) => item.classList.remove("active"));
      button.classList.add("active");
      byId(button.dataset.scrollTarget).scrollIntoView({ behavior: "smooth", block: "start" });
    });
  });
  document.querySelector("[data-open-layouts]").addEventListener("click", () => {
    switchPanel("layouts", true);
  });

  byId("demo").addEventListener("click", async () => {
    await api("/api/demo-data", { method: "POST", body: "{}" });
    await Promise.all([safeRefresh(), refreshLayoutRecommendations()]);
  });
  byId("reset").addEventListener("click", async () => {
    if (!window.confirm("Supprimer les compteurs locaux ?")) {
      return;
    }
    await api("/api/reset", { method: "POST", body: "{}" });
    state.selectedKey = null;
    state.capturingKey = false;
    state.transitionDetailed = false;
    await Promise.all([safeRefresh(), refreshLayoutRecommendations()]);
  });
  byId("recalculate-layouts").addEventListener("click", refreshLayoutRecommendations);

  window.addEventListener("keydown", (event) => {
    if (state.capturingKey) {
      event.preventDefault();
      if (event.key === "Escape") {
        state.capturingKey = false;
        renderTransitions();
        return;
      }
      chooseKeyFromEvent(event);
      return;
    }
    if (event.key === "Escape" && document.body.classList.contains("keyboard-focus-mode")) {
      setInspectionMode(false);
    }
  });

  let resizeFrame = null;
  window.addEventListener("resize", () => {
    window.cancelAnimationFrame(resizeFrame);
    resizeFrame = window.requestAnimationFrame(() => {
      if (state.stats) {
        const heat = currentHeatValues();
        renderZoneHeatmap(heat.values, heat.max);
        fitKeyboardToContainer();
      }
    });
  });
}

async function setHeatmapMode(mode) {
  state.heatmapMode = mode;
  byId("mode-keys").classList.toggle("active", mode === "keys");
  byId("mode-zones").classList.toggle("active", mode === "zones");
  renderKeyboard();
}

init().catch((error) => {
  byId("app-error").textContent = `Erreur: ${error.message}`;
});
