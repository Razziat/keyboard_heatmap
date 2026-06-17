const state = {
  layout: null,
  stats: null,
  transitions: null,
  profile: "all",
  currentProfile: "default",
  heatmapMode: "keys",
  selectedKey: null,
};

const heatStops = [
  { ratio: 0, color: [37, 99, 235] },
  { ratio: 0.25, color: [34, 211, 238] },
  { ratio: 0.5, color: [34, 197, 94] },
  { ratio: 0.7, color: [250, 204, 21] },
  { ratio: 0.85, color: [249, 115, 22] },
  { ratio: 1, color: [220, 38, 38] },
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
  const [layout, profiles, current] = await Promise.all([
    api("/api/layouts/current"),
    api("/api/profiles"),
    api("/api/current-profile"),
  ]);
  state.layout = layout;
  state.currentProfile = current.profile;
  renderProfiles(profiles.profiles);
  await refresh();
  window.setInterval(refresh, 5000);
}

function renderProfiles(profiles) {
  const filter = byId("profile-filter");
  const active = byId("active-profile");
  const allButton = document.createElement("button");
  allButton.textContent = "Tous";
  allButton.className = "chip active";
  allButton.addEventListener("click", () => {
    state.profile = "all";
    setActiveChip(filter, allButton);
    refresh();
  });
  filter.appendChild(allButton);

  profiles.forEach((profile) => {
    const filterButton = document.createElement("button");
    filterButton.textContent = profile.label;
    filterButton.className = "chip";
    filterButton.addEventListener("click", () => {
      state.profile = profile.id;
      setActiveChip(filter, filterButton);
      refresh();
    });
    filter.appendChild(filterButton);

    const activeButton = document.createElement("button");
    activeButton.textContent = profile.label;
    activeButton.className = profile.id === state.currentProfile ? "chip active" : "chip";
    activeButton.addEventListener("click", async () => {
      const result = await api("/api/current-profile", {
        method: "POST",
        body: JSON.stringify({ profile: profile.id }),
      });
      state.currentProfile = result.profile;
      setActiveChip(active, activeButton);
    });
    active.appendChild(activeButton);
  });
}

function setActiveChip(container, activeButton) {
  [...container.querySelectorAll(".chip")].forEach((button) => button.classList.remove("active"));
  activeButton.classList.add("active");
}

async function refresh() {
  state.stats = await api(`/api/stats?profile=${encodeURIComponent(state.profile)}`);
  if (state.selectedKey) {
    state.transitions = await api(
      `/api/transitions?profile=${encodeURIComponent(state.profile)}&from=${encodeURIComponent(state.selectedKey)}`,
    );
  } else {
    state.transitions = null;
  }
  renderSummary();
  await renderCollectorStatus();
  renderKeyboard();
  renderLists();
  renderTransitions();
}

async function renderCollectorStatus() {
  const status = byId("collector-status");
  try {
    const collector = await api("/api/collector-status");
    if (!collector.enabled) {
      status.textContent = "Collector desactive";
      status.className = "collector-status muted";
    } else if (collector.running) {
      status.textContent = `Collector actif (pid ${collector.pid})`;
      status.className = "collector-status ok";
    } else {
      const detail = collector.exit_code === null ? "" : `, code ${collector.exit_code}`;
      status.textContent = `Collector arrete${detail}. Voir data/windows_collector.log`;
      status.className = "collector-status error";
    }
  } catch (error) {
    status.textContent = "Statut collector indisponible";
    status.className = "collector-status error";
  }
}

function renderSummary() {
  const { summary } = state.stats;
  byId("total-events").textContent = formatNumber(summary.total_events);
  byId("distinct-keys").textContent = formatNumber(summary.distinct_keys);
  byId("distinct-chars").textContent = formatNumber(summary.distinct_chars);
}

function renderKeyboard() {
  const keyboard = byId("keyboard");
  keyboard.innerHTML = "";
  const heat = currentHeatValues();
  byId("keyboard-shell").classList.toggle("zone-mode", state.heatmapMode === "zones");

  state.layout.rows.forEach((row) => {
    const rowElement = document.createElement("div");
    rowElement.className = "keyboard-row";
    row.keys.forEach((key) => {
      const value = heat.values.get(key.code) || 0;
      const ratio = heat.max ? value / heat.max : 0;
      const keyElement = document.createElement("button");
      keyElement.className = key.code === state.selectedKey ? "key selected" : "key";
      keyElement.dataset.code = key.code;
      keyElement.style.flex = `${key.width || 1} 1 0`;
      keyElement.style.background =
        state.heatmapMode === "keys" ? heatColor(value, heat.max) : "rgba(255, 255, 255, 0.9)";
      keyElement.style.color = ratio >= 0.82 ? "white" : "";
      keyElement.title = heat.titleFor(key, value);
      keyElement.innerHTML = `
        <span class="key-label">${escapeHtml(key.label)}</span>
        <span class="key-count">${heat.valueLabel(value)}</span>
      `;
      keyElement.addEventListener("click", async () => {
        state.selectedKey = key.code;
        await refresh();
      });
      rowElement.appendChild(keyElement);
    });
    keyboard.appendChild(rowElement);
  });
  updateHeatmapCaption();
  window.requestAnimationFrame(() => renderZoneHeatmap(heat.values, heat.max));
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
        if (key.code === state.selectedKey) {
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
    const selected = layoutKeyLabel(state.selectedKey);
    caption.textContent = `Probabilite de la touche suivante apres ${selected}.`;
    return;
  }
  caption.textContent =
    state.heatmapMode === "zones"
      ? "Vue continue : la couleur est superposee aux touches."
      : "Blanc si inutilisee, bleu si peu utilisee, rouge si tres utilisee.";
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
  const ratio = window.devicePixelRatio || 1;
  canvas.style.width = `${width}px`;
  canvas.style.height = `${height}px`;
  canvas.width = Math.ceil(width * ratio);
  canvas.height = Math.ceil(height * ratio);

  const context = canvas.getContext("2d");
  context.setTransform(ratio, 0, 0, ratio, 0, 0);
  context.clearRect(0, 0, width, height);

  [...keyboard.querySelectorAll(".key")].forEach((keyElement) => {
    const code = keyElement.dataset.code;
    const value = values.get(code) || 0;
    if (!value || !max) {
      return;
    }
    const localRatio = Math.min(1, value / max);
    const color = interpolateHeatColor(localRatio);
    const x = keyElement.offsetLeft + keyElement.offsetWidth / 2;
    const y = keyElement.offsetTop + keyElement.offsetHeight / 2;
    const radius = Math.max(keyElement.offsetWidth, keyElement.offsetHeight) * 2.25;
    const alpha = 0.48 + localRatio * 0.34;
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

function interpolateHeatColor(ratio) {
  let lower = heatStops[0];
  let upper = heatStops[heatStops.length - 1];
  for (let index = 1; index < heatStops.length; index += 1) {
    if (ratio <= heatStops[index].ratio) {
      lower = heatStops[index - 1];
      upper = heatStops[index];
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
  renderList("top-chars", state.stats.chars, (item) => {
    const label = item.char === " " ? "Espace" : item.char;
    return `<strong>${escapeHtml(label)}</strong><span>${formatNumber(item.total)}</span>`;
  });
  renderList("top-chords", state.stats.chords, (item) => {
    return `<strong>${escapeHtml(item.chord)}</strong><span>${formatNumber(item.total)}</span>`;
  });
  renderList("recommendations", state.stats.recommendations, (item) => {
    return `<strong>${escapeHtml(item.title)}</strong><span>${escapeHtml(item.detail)}</span>`;
  });
}

function renderTransitions() {
  const help = byId("transition-help");
  if (!state.selectedKey) {
    const total = state.stats.transition_summary?.total_transitions || 0;
    help.textContent = total
      ? `${formatNumber(total)} transitions N+1 agregees. Clique sur une touche pour explorer.`
      : "Clique sur une touche pour voir les touches les plus probables juste apres.";
    renderList("next-keys", [], () => "");
    return;
  }

  const selected = layoutKeyLabel(state.selectedKey);
  const rows = state.transitions?.transitions || [];
  help.textContent = rows.length
    ? `Touches les plus probables juste apres ${selected}.`
    : `Pas encore assez de transitions apres ${selected}.`;
  renderList("next-keys", rows.slice(0, 10), (item) => {
    const label = layoutKeyLabel(item.to_physical_code, item.to_key_name);
    return `<strong>${escapeHtml(label)}</strong><span>${formatPercent(item.probability)} · ${formatNumber(item.total)}</span>`;
  });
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
  rows.forEach((row) => {
    const item = document.createElement("li");
    item.innerHTML = renderRow(row);
    container.appendChild(item);
  });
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

function layoutKeyLabel(code, fallback = code) {
  for (const row of state.layout.rows) {
    const key = row.keys.find((item) => item.code === code);
    if (key) {
      return key.label.replace(/\n/g, " / ");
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

byId("refresh").addEventListener("click", refresh);
byId("mode-keys").addEventListener("click", async () => {
  state.heatmapMode = "keys";
  byId("mode-keys").classList.add("active");
  byId("mode-zones").classList.remove("active");
  await refresh();
});
byId("mode-zones").addEventListener("click", async () => {
  state.heatmapMode = "zones";
  byId("mode-zones").classList.add("active");
  byId("mode-keys").classList.remove("active");
  await refresh();
});
byId("clear-selection").addEventListener("click", async () => {
  state.selectedKey = null;
  state.transitions = null;
  await refresh();
});
byId("demo").addEventListener("click", async () => {
  await api("/api/demo-data", { method: "POST", body: "{}" });
  await refresh();
});
byId("reset").addEventListener("click", async () => {
  if (!window.confirm("Supprimer les compteurs locaux ?")) {
    return;
  }
  await api("/api/reset", { method: "POST", body: "{}" });
  await refresh();
});

init().catch((error) => {
  byId("app-error").textContent = `Erreur: ${error.message}`;
});
