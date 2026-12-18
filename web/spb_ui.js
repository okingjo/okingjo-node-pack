import { app } from "../../scripts/app.js";

const NODE_NAME = "OKP_StructuredPromptBatch";
const CSS_ID = "okp-spb-css";
const API = "/okp/spb";

const CSS = `
.okp-panel { display:flex; flex-direction:column; gap:4px; padding:4px 6px 6px; box-sizing:border-box;
  height:100%; overflow:hidden;
  color: var(--input-text, #ddd); font-size:12px; font-family:inherit; }
.okp-row { display:flex; gap:4px; align-items:center; flex-wrap:wrap; }
.okp-btn { flex:0 0 auto; background: var(--comfy-input-bg, #222); color: var(--input-text, #ddd);
  border:1px solid var(--border-color, #444); border-radius:4px; padding:2px 7px; cursor:pointer; font-size:11px; }
.okp-btn:hover { background: var(--comfy-menu-bg, #333); border-color:#888; }
.okp-sel { flex:1 1 auto; min-width:0; background: var(--comfy-input-bg, #222); color: var(--input-text, #ddd);
  border:1px solid var(--border-color, #444); border-radius:4px; padding:2px 4px; font-size:11px; }
.okp-list { flex:1 1 auto; min-height:42px; overflow-y:auto; border:1px solid var(--border-color, #3a3a3a);
  border-radius:4px; padding:3px; background: rgba(0,0,0,.18); }
.okp-grp { display:flex; align-items:center; gap:5px; padding:1px 2px; border-radius:3px; cursor:pointer; }
.okp-grp:hover { background: rgba(255,255,255,.07); }
.okp-grp input { margin:0; cursor:pointer; }
.okp-gname { flex:1 1 auto; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.okp-gcount { flex:0 0 auto; opacity:.55; font-variant-numeric: tabular-nums; }
.okp-empty { opacity:.5; padding:2px; }
.okp-barwrap { position:relative; height:12px; border-radius:6px; background: rgba(255,255,255,.10); overflow:hidden; }
.okp-bar { position:absolute; inset:0 auto 0 0; width:0%; border-radius:6px;
  background: linear-gradient(90deg,#3b82f6,#22d3ee); transition: width .25s ease; }
.okp-bar.okp-done { background: linear-gradient(90deg,#16a34a,#4ade80); }
.okp-stat { display:flex; justify-content:space-between; gap:6px; opacity:.9; font-variant-numeric: tabular-nums; }
.okp-err { color:#f87171; }
.okp-ok { color:#4ade80; }
`;

function injectCSS() {
  if (document.getElementById(CSS_ID)) return;
  const style = document.createElement("style");
  style.id = CSS_ID;
  style.textContent = CSS;
  document.head.appendChild(style);
}

function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text != null) node.textContent = text;
  return node;
}

function parseSelection(spec, count) {
  const out = new Set();
  const text = (spec || "").trim();
  if (!text || text.toLowerCase() === "all" || text === "*") {
    for (let i = 0; i < count; i++) out.add(i);
    return out;
  }
  const include = [];
  const exclude = [];
  for (const token of text.split(/[,;，、\s]+/).filter(Boolean)) {
    const negative = token[0] === "-" || token[0] === "!";
    const value = parseInt(token.replace(/^[-!]+/, ""), 10);
    if (!isNaN(value)) (negative ? exclude : include).push(value - 1);
  }
  if (include.length) include.forEach((i) => out.add(i));
  else for (let i = 0; i < count; i++) out.add(i);
  exclude.forEach((i) => out.delete(i));
  return out;
}

function selectionToSpec(set, count) {
  if (count > 0 && set.size === count) return "all";
  return [...set].sort((a, b) => a - b).map((i) => i + 1).join(",");
}

function widget(node, name) {
  return (node.widgets || []).find((w) => w.name === name);
}

function basename(path) {
  return (path || "").split(/[\\/]/).pop() || "";
}

function setup(node) {
  injectCSS();

  const panel = el("div", "okp-panel");
  panel.addEventListener("pointerdown", (e) => e.stopPropagation());
  panel.addEventListener("wheel", (e) => e.stopPropagation(), { passive: true });

  // file dropdown + read
  const row1 = el("div", "okp-row");
  const select = el("select", "okp-sel");
  select.appendChild(el("option", null, "(files in input dir…)"));
  const btnRead = el("button", "okp-btn", "Read");
  row1.append(select, btnRead);

  // group list
  const list = el("div", "okp-list");
  list.appendChild(el("div", "okp-empty", "Click 'Read' to list groups"));

  // progress
  const stat = el("div", "okp-stat");
  const statLeft = el("span", null, "-");
  const statRight = el("span", null, "");
  stat.append(statLeft, statRight);
  const barWrap = el("div", "okp-barwrap");
  const bar = el("div", "okp-bar");
  barWrap.appendChild(bar);

  // buttons
  const row3 = el("div", "okp-row");
  const btnAll = el("button", "okp-btn", "All");
  const btnInvert = el("button", "okp-btn", "Invert");
  const btnRefresh = el("button", "okp-btn", "↻ Refresh");
  const btnBack = el("button", "okp-btn", "↺ Back");
  const btnReset = el("button", "okp-btn", "Reset");
  row3.append(btnAll, btnInvert, btnRefresh, btnBack, btnReset);

  panel.append(row1, list, stat, barWrap, row3);

  const domWidget = node.addDOMWidget("okp_panel", "okp_panel", panel, {
    serialize: false,
    hideOnZoom: false,
    getValue: () => "",
    setValue: () => {},
  });
  if (domWidget) domWidget.computeSize = () => [node.size[0] - 20, 200];

  const fileWidget = widget(node, "file_path");
  const groupsWidget = widget(node, "groups");
  const labelWidget = widget(node, "label");
  const snapshotWidget = widget(node, "snapshot");
  if (snapshotWidget) {
    // hidden bookkeeping widget: binds a queued run to the content hash the panel read.
    // modern frontend reads these flags, older LiteGraph reads computeSize
    snapshotWidget.hidden = true;
    snapshotWidget.type = "hidden";
    snapshotWidget.computeSize = () => [0, -4];
  }

  let groups = [];
  let lastTotal = 0;
  let done = false;
  let staleFile = false;

  function setStatus(left, right, cls) {
    statLeft.textContent = left;
    statRight.textContent = right || "";
    statLeft.className = cls || "";
  }

  function renderProgress(index, total) {
    lastTotal = total;
    const pct = total > 0 ? Math.min(100, (index / total) * 100) : 0;
    bar.style.width = pct + "%";
    bar.classList.toggle("okp-done", done || (total > 0 && index >= total));
  }

  function currentSelection() {
    return parseSelection(groupsWidget ? groupsWidget.value : "all", groups.length);
  }

  function writeSelection(set) {
    if (!groupsWidget) return;
    groupsWidget.value = selectionToSpec(set, groups.length);
    if (node.graph) node.graph.setDirtyCanvas(true, false);
  }

  function selectedNames() {
    const set = currentSelection();
    const names = [];
    groups.forEach((group, i) => {
      if (set.has(i)) names.push(group.name);
    });
    return names.sort();
  }

  function updateIdleLabel() {
    const chosen = currentSelection();
    const items = groups.reduce((acc, g, i) => acc + (chosen.has(i) ? g.count : 0), 0);
    if (!done) {
      setStatus(
        `idle: ${items} items / ${chosen.size} of ${groups.length} groups`,
        staleFile ? "file changed - press Read" : "",
        staleFile ? "okp-err" : ""
      );
    }
  }

  function renderGroups() {
    list.innerHTML = "";
    if (!groups.length) {
      list.appendChild(el("div", "okp-empty", "Click 'Read' to list groups"));
      return;
    }
    const chosen = currentSelection();
    groups.forEach((group, i) => {
      const row = el("label", "okp-grp");
      const box = document.createElement("input");
      box.type = "checkbox";
      box.checked = chosen.has(i);
      box.onchange = () => {
        const set = currentSelection();
        box.checked ? set.add(i) : set.delete(i);
        writeSelection(set);
        done = false;
        bar.classList.remove("okp-done");
        renderProgress(0, 0);
        updateIdleLabel();
      };
      const name = el("span", "okp-gname", group.name || `Group ${i + 1}`);
      name.title = group.name || `Group ${i + 1}`;
      row.append(box, name, el("span", "okp-gcount", `${group.count}`));
      list.appendChild(row);
    });
    updateIdleLabel();
  }

  async function loadFiles() {
    try {
      const data = await fetch(`${API}/files`).then((r) => r.json());
      if (!data.ok) throw new Error(data.error || "cannot list directory");
      select.innerHTML = "";
      select.appendChild(el("option", null, "(files in input dir…)"));
      (data.files || []).forEach((file) => {
        const option = el("option", null, file.name);
        option.value = file.name;
        select.appendChild(option);
      });
      if (fileWidget && fileWidget.value &&
          (data.files || []).some((f) => f.name === basename(fileWidget.value))) {
        select.value = basename(fileWidget.value);
      }
    } catch (err) {
      console.warn("[OKP] list files failed:", err);
    }
  }

  async function readFile() {
    const path = (fileWidget ? fileWidget.value : "").trim();
    if (!path) {
      setStatus("set file_path first", "", "okp-err");
      return;
    }
    setStatus("reading…", "");
    try {
      const data = await fetch(`${API}/read?path=${encodeURIComponent(path)}`).then((r) => r.json());
      if (!data.ok) throw new Error(data.error || "read failed");

      // keep the selection by group NAME: indices shift when the file is edited
      const previous = groups.length ? new Set(selectedNames()) : null;

      groups = data.groups || [];
      done = false;
      staleFile = false;
      if (snapshotWidget) snapshotWidget.value = data.hash || "";
      bar.classList.remove("okp-done");

      if (previous) {
        const kept = new Set();
        groups.forEach((group, i) => {
          if (previous.has(group.name)) kept.add(i);
        });
        writeSelection(kept.size ? kept : new Set(groups.map((_, i) => i)));
      }
      renderGroups();
      renderProgress(0, 0);
      setStatus(`loaded ${groups.length} groups / ${data.total} items`, "");
      await refreshState();
    } catch (err) {
      groups = [];
      renderGroups();
      setStatus(String(err.message || err), "", "okp-err");
    }
  }

  function slotName() {
    return (labelWidget && labelWidget.value.trim()) || basename(fileWidget ? fileWidget.value : "");
  }

  function stateMatches(state) {
    if (!state || !state.sel || !groups.length) return false;
    if (state.path && fileWidget && basename(state.path) !== basename(fileWidget.value)) return false;
    if (snapshotWidget && snapshotWidget.value && state.sig && state.sig !== snapshotWidget.value) {
      return false;
    }
    const mine = selectedNames();
    const theirs = [...state.sel].sort();
    return mine.length === theirs.length && mine.every((name, i) => name === theirs[i]);
  }

  async function refreshState() {
    try {
      const data = await fetch(`${API}/state?label=${encodeURIComponent(slotName())}`).then((r) => r.json());
      const state = (data && data.state) || {};
      // a saved cursor only means something for the file + selection currently loaded
      if (!stateMatches(state)) {
        done = false;
        bar.classList.remove("okp-done");
        renderProgress(0, 0);
        updateIdleLabel();
        return;
      }
      const total = state.total || lastTotal;
      const cursor = state.cursor == null ? 0 : state.cursor;
      done = !!state.done;
      const shown = state.done ? (total || cursor) : Math.min(cursor, total || cursor);
      renderProgress(shown, total);
      if (total) {
        setStatus(
          `${shown} / ${total} done`,
          state.done ? "✓ finished (Reset to run again)" : `next #${Math.min(cursor + 1, total)}`,
          state.done ? "okp-ok" : ""
        );
      } else {
        updateIdleLabel();
      }
    } catch (err) {
      /* polling failures must never break generation */
    }
  }

  async function checkFileHash() {
    if (!snapshotWidget || !groups.length || !fileWidget) return;
    const path = (fileWidget.value || "").trim();
    if (!path) return;
    try {
      const data = await fetch(`${API}/hash?path=${encodeURIComponent(path)}`).then((r) => r.json());
      const changed = !!data.hash && data.hash !== snapshotWidget.value;
      if (changed !== staleFile) {
        staleFile = changed;
      }
    } catch (err) {
      /* ignore */
    }
  }

  btnRead.onclick = readFile;
  select.onchange = () => {
    if (!select.value || !fileWidget) return;
    fileWidget.value = select.value;
    if (node.graph) node.graph.setDirtyCanvas(true, false);
    readFile();
  };
  btnAll.onclick = () => {
    if (!groups.length) return;
    writeSelection(new Set(groups.map((_, i) => i)));
    done = false;
    bar.classList.remove("okp-done");
    renderGroups();
  };
  btnInvert.onclick = () => {
    if (!groups.length) return;
    const chosen = currentSelection();
    const inverted = new Set();
    groups.forEach((_, i) => {
      if (!chosen.has(i)) inverted.add(i);
    });
    writeSelection(inverted);
    done = false;
    bar.classList.remove("okp-done");
    renderGroups();
  };
  btnRefresh.onclick = () => refreshState();
  btnBack.onclick = async () => {
    await fetch(`${API}/back?label=${encodeURIComponent(slotName())}`);
    await refreshState();
  };
  btnReset.onclick = async () => {
    await fetch(`${API}/reset?label=${encodeURIComponent(slotName())}`);
    done = false;
    bar.classList.remove("okp-done");
    renderProgress(0, lastTotal);
    await refreshState();
  };

  try {
    app.api.addEventListener("okp_spb_progress", (event) => {
      const detail = event.detail || {};
      if (String(detail.node) !== String(node.id)) return;
      if (detail.error) {
        setStatus(String(detail.error), "", "okp-err");
        return;
      }
      if (detail.total) {
        done = !!detail.done;
        renderProgress(detail.done ? detail.total : detail.index || 0, detail.total);
        const group = detail.group ? `${detail.group} ${detail.gi || ""}/${detail.gt || ""}` : "";
        setStatus(
          detail.done ? `${detail.total} / ${detail.total} done` : `${detail.index} / ${detail.total} done`,
          detail.done ? "✓ finished" : group,
          detail.done ? "okp-ok" : ""
        );
      }
    });
  } catch (err) {
    console.warn("[OKP] event listener unavailable, falling back to polling", err);
  }

  let busy = false;
  try {
    app.api.addEventListener("execution_start", () => {
      busy = true;
    });
    ["execution_success", "execution_error", "execution_interrupted"].forEach((name) =>
      app.api.addEventListener(name, () => {
        busy = false;
        refreshState();
      })
    );
  } catch (err) {
    /* ignore */
  }

  const slowTimer = setInterval(() => {
    refreshState();
    checkFileHash();
  }, 2500);
  const fastTimer = setInterval(() => {
    if (busy) refreshState();
  }, 700);

  const previousRemoved = node.onRemoved;
  node.onRemoved = function () {
    clearInterval(slowTimer);
    clearInterval(fastTimer);
    return previousRemoved ? previousRemoved.apply(this, arguments) : undefined;
  };

  loadFiles();
  refreshState();
  if (node.size[0] < 340) node.setSize([340, Math.max(node.size[1], 300)]);
}

app.registerExtension({
  name: "OKP.StructuredPromptBatch.UI",
  async beforeRegisterNodeDef(nodeType, nodeData) {
    if (nodeData.name !== NODE_NAME) return;
    const onCreated = nodeType.prototype.onNodeCreated;
    nodeType.prototype.onNodeCreated = function () {
      const result = onCreated ? onCreated.apply(this, arguments) : undefined;
      try {
        setup(this);
      } catch (err) {
        console.warn("[OKP] panel init failed (node still works, use the groups field)", err);
      }
      return result;
    };
  },
});