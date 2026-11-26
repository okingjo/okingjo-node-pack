import { app } from "../../scripts/app.js";

const NODE_NAME = "StructuredPromptBatch";
const CSS_ID = "spb-ui-css";

const CSS = `
.spb-panel { display:flex; flex-direction:column; gap:4px; padding:4px 6px 6px; box-sizing:border-box;
  height:100%; overflow:hidden;
  color: var(--input-text, #ddd); font-size:12px; font-family:inherit; }
.spb-row { display:flex; gap:4px; align-items:center; flex-wrap:wrap; }
.spb-btn { flex:0 0 auto; background: var(--comfy-input-bg, #222); color: var(--input-text, #ddd);
  border:1px solid var(--border-color, #444); border-radius:4px; padding:2px 7px; cursor:pointer; font-size:11px; }
.spb-btn:hover { background: var(--comfy-menu-bg, #333); border-color:#888; }
.spb-sel { flex:1 1 auto; min-width:0; background: var(--comfy-input-bg, #222); color: var(--input-text, #ddd);
  border:1px solid var(--border-color, #444); border-radius:4px; padding:2px 4px; font-size:11px; }
.spb-list { flex:1 1 auto; min-height:42px; overflow-y:auto; border:1px solid var(--border-color, #3a3a3a);
  border-radius:4px; padding:3px; background: rgba(0,0,0,.18); }
.spb-grp { display:flex; align-items:center; gap:5px; padding:1px 2px; border-radius:3px; cursor:pointer; }
.spb-grp:hover { background: rgba(255,255,255,.07); }
.spb-grp input { margin:0; cursor:pointer; }
.spb-gname { flex:1 1 auto; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.spb-gcount { flex:0 0 auto; opacity:.55; font-variant-numeric: tabular-nums; }
.spb-empty { opacity:.5; padding:2px; }
.spb-barwrap { position:relative; height:12px; border-radius:6px; background: rgba(255,255,255,.10); overflow:hidden; }
.spb-bar { position:absolute; inset:0 auto 0 0; width:0%; border-radius:6px;
  background: linear-gradient(90deg,#3b82f6,#22d3ee); transition: width .25s ease; }
.spb-bar.spb-done { background: linear-gradient(90deg,#16a34a,#4ade80); }
.spb-stat { display:flex; justify-content:space-between; gap:6px; opacity:.9; font-variant-numeric: tabular-nums; }
.spb-err { color:#f87171; }
.spb-ok { color:#4ade80; }
`;

function injectCSS() {
  if (document.getElementById(CSS_ID)) return;
  const s = document.createElement("style");
  s.id = CSS_ID;
  s.textContent = CSS;
  document.head.appendChild(s);
}

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}

function parseSel(spec, count) {
  const out = new Set();
  const s = (spec || "").trim();
  if (!s || s.toLowerCase() === "all" || s === "*" || s === "全部") {
    for (let i = 0; i < count; i++) out.add(i);
    return out;
  }
  const inc = [];
  const exc = [];
  for (const tok of s.split(/[,;，、\s]+/).filter(Boolean)) {
    const neg = tok[0] === "-" || tok[0] === "!";
    const n = parseInt(tok.replace(/^[-!]+/, ""), 10);
    if (!isNaN(n)) (neg ? exc : inc).push(n - 1);
  }
  if (inc.length) inc.forEach((i) => out.add(i));
  else for (let i = 0; i < count; i++) out.add(i);
  exc.forEach((i) => out.delete(i));
  return out;
}

function selToSpec(set, count) {
  if (set.size === count) return "all";
  return [...set].sort((a, b) => a - b).map((i) => i + 1).join(",");
}

function nodeWidget(node, name) {
  return (node.widgets || []).find((w) => w.name === name);
}

function basename(p) {
  return (p || "").split(/[\\/]/).pop() || "";
}

function setup(node) {
  injectCSS();

  const panel = el("div", "spb-panel");
  panel.addEventListener("pointerdown", (e) => e.stopPropagation());
  panel.addEventListener("wheel", (e) => e.stopPropagation(), { passive: true });

  // ---- 第一行：文件下拉 + 读取 ----
  const row1 = el("div", "spb-row");
  const sel = el("select", "spb-sel");
  sel.appendChild(el("option", null, "（input 目录文件…）"));
  const btnRead = el("button", "spb-btn", "读取");
  row1.append(sel, btnRead);

  // ---- 组列表 ----
  const list = el("div", "spb-list");
  list.appendChild(el("div", "spb-empty", "点『读取』列出组"));

  // ---- 进度 ----
  const stat = el("div", "spb-stat");
  const statL = el("span", null, "—");
  const statR = el("span", null, "");
  stat.append(statL, statR);
  const barwrap = el("div", "spb-barwrap");
  const bar = el("div", "spb-bar");
  barwrap.appendChild(bar);

  // ---- 按钮 ----
  const row3 = el("div", "spb-row");
  const btnAll = el("button", "spb-btn", "全选");
  const btnNone = el("button", "spb-btn", "反选");
  const btnRefresh = el("button", "spb-btn", "↻ 刷新");
  const btnBack = el("button", "spb-btn", "↺ 回退");
  const btnReset = el("button", "spb-btn", "重置");
  row3.append(btnAll, btnNone, btnRefresh, btnBack, btnReset);

  panel.append(row1, list, stat, barwrap, row3);

  const widget = node.addDOMWidget("spb_panel", "spb_panel", panel, {
    serialize: false,
    hideOnZoom: false,
    getValue: () => "",
    setValue: () => {},
  });
  if (widget) widget.computeSize = () => [node.size[0] - 20, 200];

  const fileW = nodeWidget(node, "file_path");
  const groupsW = nodeWidget(node, "groups");
  const labelW = nodeWidget(node, "label");

  let groups = [];
  let lastIndex = 0;
  let lastTotal = 0;
  let done = false;

  function setStatus(textL, textR, cls) {
    statL.textContent = textL;
    statR.textContent = textR || "";
    statL.className = cls || "";
  }

  function renderProgress(index, total) {
    lastIndex = index;
    lastTotal = total;
    const pct = total > 0 ? Math.min(100, (index / total) * 100) : 0;
    bar.style.width = pct + "%";
    bar.classList.toggle("spb-done", done || (total > 0 && index >= total));
  }

  function currentSel() {
    return parseSel(groupsW ? groupsW.value : "all", groups.length);
  }

  function writeSel(set) {
    if (!groupsW) return;
    groupsW.value = selToSpec(set, groups.length);
    if (node.graph) node.graph.setDirtyCanvas(true, false);
  }

  function renderGroups() {
    list.innerHTML = "";
    if (!groups.length) {
      list.appendChild(el("div", "spb-empty", "点『读取』列出组"));
      return;
    }
    const chosen = currentSel();
    groups.forEach((g, i) => {
      const row = el("label", "spb-grp");
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.checked = chosen.has(i);
      cb.onchange = () => {
        const s = currentSel();
        cb.checked ? s.add(i) : s.delete(i);
        writeSel(s);
        updateLabel();
      };
      const name = el("span", "spb-gname", g.name || `组${i + 1}`);
      name.title = g.name || `组${i + 1}`;
      row.append(cb, name, el("span", "spb-gcount", `${g.count}`));
      list.appendChild(row);
    });
    updateLabel();
  }

  function updateLabel() {
    const chosen = currentSel();
    const n = groups.reduce((acc, g, i) => acc + (chosen.has(i) ? g.count : 0), 0);
    const gl = groups.length;
    if (!done) setStatus(`待跑 ${n} 张 / 已选 ${chosen.size || 0} 组（共 ${gl} 组）`, "");
  }

  async function loadFiles() {
    try {
      const r = await fetch("/spb/files").then((x) => x.json());
      if (!r.ok) throw new Error(r.error || "读取目录失败");
      sel.innerHTML = "";
      sel.appendChild(el("option", null, "（input 目录文件…）"));
      (r.files || []).forEach((f) => {
        const o = el("option", null, f.name);
        o.value = f.name;
        sel.appendChild(o);
      });
      if (fileW && fileW.value && (r.files || []).some((f) => f.name === basename(fileW.value))) {
        sel.value = basename(fileW.value);
      }
    } catch (e) {
      console.warn("[SPB] 列文件失败:", e);
    }
  }

  async function readFile() {
    const path = (fileW ? fileW.value : "").trim();
    if (!path) {
      setStatus("先填 file_path 或选一个文件", "", "spb-err");
      return;
    }
    setStatus("读取中…", "");
    try {
      const r = await fetch(`/spb/read?path=${encodeURIComponent(path)}`).then((x) => x.json());
      if (!r.ok) throw new Error(r.error || "读取失败");
      groups = r.groups || [];
      done = false;
      bar.classList.remove("spb-done");
      renderGroups();
      renderProgress(0, 0);
      setStatus(`已读取 ${groups.length} 组 / ${r.total} 条`, "");
      await refreshState();
    } catch (e) {
      groups = [];
      renderGroups();
      setStatus(String(e.message || e), "", "spb-err");
    }
  }

  async function refreshState() {
    const label = (labelW && labelW.value.trim()) || basename(fileW ? fileW.value : "");
    try {
      const r = await fetch(`/spb/state?label=${encodeURIComponent(label)}`).then((x) => x.json());
      const st = (r && r.state) || {};
      const total = st.total || lastTotal;
      const cursor = st.cursor == null ? 0 : st.cursor;
      done = !!st.done;
      const shown = st.done ? (total || cursor) : Math.min(cursor, total || cursor);
      renderProgress(shown, total);
      if (total) {
        const tail = st.done ? "✓ 已完成" : `下一条 #${Math.min(cursor + 1, total)}`;
        setStatus(`已跑 ${shown} / ${total}`, tail, st.done ? "spb-ok" : "");
      } else {
        updateLabel();
      }
    } catch (e) {
      /* 静默：轮询失败不影响生成 */
    }
  }

  btnRead.onclick = readFile;
  sel.onchange = () => {
    if (!sel.value || !fileW) return;
    fileW.value = sel.value;
    if (node.graph) node.graph.setDirtyCanvas(true, false);
    readFile();
  };
  btnAll.onclick = () => {
    if (!groups.length) return;
    writeSel(new Set(groups.map((_, i) => i)));
    renderGroups();
  };
  btnNone.onclick = () => {
    if (!groups.length) return;
    const s = currentSel();
    const inv = new Set();
    groups.forEach((_, i) => {
      if (!s.has(i)) inv.add(i);
    });
    writeSel(inv);
    renderGroups();
  };
  btnRefresh.onclick = () => {
    refreshState();
  };
  btnBack.onclick = async () => {
    const label = (labelW && labelW.value.trim()) || basename(fileW ? fileW.value : "");
    await fetch(`/spb/back?label=${encodeURIComponent(label)}`);
    await refreshState();
  };
  btnReset.onclick = async () => {
    const label = (labelW && labelW.value.trim()) || basename(fileW ? fileW.value : "");
    await fetch(`/spb/reset?label=${encodeURIComponent(label)}`);
    await refreshState();
  };

  // 后端 send_sync 推送
  try {
    app.api.addEventListener("spb_progress", (ev) => {
      const d = ev.detail || {};
      if (String(d.node) !== String(node.id)) return;
      if (d.error) {
        setStatus(String(d.error), "", "spb-err");
        return;
      }
      if (d.total) {
        done = !!d.done;
        renderProgress(d.done ? d.total : d.index || 0, d.total);
        const g = d.group ? `${d.group} ${d.gi || ""}/${d.gt || ""}` : "";
        setStatus(
          d.done ? `已跑 ${d.total} / ${d.total}` : `已跑 ${d.index} / ${d.total}`,
          d.done ? "✓ 已完成" : g,
          d.done ? "spb-ok" : ""
        );
      }
    });
  } catch (e) {
    console.warn("[SPB] 事件监听失败，仅用轮询", e);
  }

  // 队列运行中勤刷新，空闲时慢刷新
  let active = false;
  try {
    app.api.addEventListener("execution_start", () => {
      active = true;
    });
    ["execution_success", "execution_error", "execution_interrupted"].forEach((ev) =>
      app.api.addEventListener(ev, () => {
        active = false;
        refreshState();
      })
    );
  } catch (e) {
    /* ignore */
  }

  const timer = setInterval(() => {
    if (node.graph && node.graph._spb_detached) return;
    refreshState();
  }, 2500);
  const fast = setInterval(() => {
    if (active) refreshState();
  }, 700);

  const onRemoved = node.onRemoved;
  node.onRemoved = function () {
    clearInterval(timer);
    clearInterval(fast);
    return onRemoved ? onRemoved.apply(this, arguments) : undefined;
  };

  loadFiles();
  refreshState();
  if (node.size[0] < 340) node.setSize([340, Math.max(node.size[1], 300)]);
}

app.registerExtension({
  name: "SPB.UI",
  async beforeRegisterNodeDef(nodeType, nodeData) {
    if (nodeData.name !== NODE_NAME) return;
    const onCreated = nodeType.prototype.onNodeCreated;
    nodeType.prototype.onNodeCreated = function () {
      const r = onCreated ? onCreated.apply(this, arguments) : undefined;
      try {
        setup(this);
      } catch (e) {
        console.warn("[SPB] UI 初始化失败（节点仍可用，手填 groups）", e);
      }
      return r;
    };
  },
});