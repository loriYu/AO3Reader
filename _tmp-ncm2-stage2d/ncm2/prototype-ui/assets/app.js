/*
 * NCM 2.0 UI 原型 · 前端逻辑（纯前端，演示数据内嵌，不接后端 / 云盘）。
 * 所有写操作均为界面模拟，按钮与结果明确标注“演示”，不宣称真实上传 / 删除 /
 * 归档 / 同步成功；不绕过授权、二次确认与审计展示位。
 */
(function (global) {
  "use strict";

  const { BOOKS, TASKS, CLOUD, AUDIT, ANOMALIES, GRANTS } = global.NCM_DEMO;
  const Themes = global.NCM_THEMES;

  const STORE_KEY = "ncm2_proto.state";

  const STATUS_LABEL = { completed: "完结", ongoing: "未完结", unknown: "未知" };
  const ARCH_LABEL = { yes: "已归档", no: "未归档" };
  const CLOUD_LABEL = { yes: "已备份", partial: "部分备份", none: "未备份" };
  const TASK_LABEL = { running: "进行中", done: "已完成", failed: "失败", queued: "排队中" };

  const NAV = [
    { id: "home", label: "首页", icon: "◧" },
    { id: "library", label: "资料列表", icon: "☰" },
    { id: "tasks", label: "任务中心", icon: "✓" },
    { id: "cloud", label: "云端管理", icon: "☁" },
    { id: "security", label: "安全与审计", icon: "⛨" },
    { id: "themes", label: "主题中心", icon: "◐" },
    { id: "settings", label: "设置", icon: "⚙" },
  ];

  const LAYOUTS = [
    { id: "sidebar", label: "A · 左侧固定菜单" },
    { id: "topbar", label: "B · 顶部横向菜单" },
    { id: "sidebar-toolbar", label: "C · 左侧菜单 + 顶部工具栏" },
  ];

  // ---------- 状态 ----------
  const ROUTES = ["home", "library", "detail", "tasks", "cloud", "security", "themes", "settings"];
  function hashRoute() {
    const h = (location.hash || "").replace("#", "");
    if (h.startsWith("detail:")) return "detail";
    return ROUTES.includes(h) ? h : "home";
  }
  function hashDetailId() {
    const h = (location.hash || "").replace("#", "");
    return h.startsWith("detail:") ? h.slice(7) : null;
  }

  // URL 查询参数（演示直达，如 ?theme=home&layout=topbar&mode=family），便于预览与留证。
  function queryOverrides() {
    const q = new URLSearchParams(location.search);
    const out = {};
    if (q.get("theme")) out.themeId = q.get("theme");
    if (q.get("layout")) out.layout = q.get("layout");
    if (q.get("mode")) out.mode = q.get("mode");
    return out;
  }

  function defaultState() {
    return {
      route: hashRoute(),
      layout: "sidebar",
      themeId: "office",
      mode: "office", // office 办公 / family 家庭，与主题解耦
      detailId: hashDetailId(),
      lib: {
        query: "", status: "all", archived: "all", cloud: "all",
        author: "all", tag: "all",
        sortBy: "updatedAt", sortDir: "desc", page: 1, perPage: 8,
      },
      editor: null, // 主题编辑器草稿
    };
  }

  let state = loadState();

  function loadState() {
    const d = defaultState();
    let s = d;
    try {
      const raw = JSON.parse(localStorage.getItem(STORE_KEY) || "null");
      if (raw) s = Object.assign(d, raw, { lib: Object.assign(d.lib, raw.lib || {}) });
    } catch (e) { s = d; }
    Object.assign(s, queryOverrides());
    return s;
  }

  function persist() {
    localStorage.setItem(STORE_KEY, JSON.stringify({
      layout: state.layout, themeId: state.themeId, mode: state.mode,
    }));
  }

  // ---------- 工具 ----------
  const $ = (sel) => document.querySelector(sel);
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[c]));
  }
  function countBy(arr, fn) { return arr.filter(fn).length; }

  // ---------- 主题 / 模式应用 ----------
  function kebab(k) { return k.replace(/[A-Z]/g, (m) => "-" + m.toLowerCase()); }
  function applyPalette(p) {
    const root = document.documentElement.style;
    Object.entries(p).forEach(([k, v]) => root.setProperty("--" + kebab(k), v));
  }

  function applyTheme() {
    const t = Themes.findTheme(state.themeId) || Themes.OFFICIAL_THEMES[0];
    applyPalette(t.palette);
    document.body.dataset.mode = state.mode;
  }

  function distBy(field) {
    const map = new Map();
    BOOKS.forEach((b) => {
      const key = field === "author" ? b.author : null;
      if (field === "author") {
        map.set(key, (map.get(key) || 0) + 1);
      } else {
        b.tags.forEach((t) => map.set(t, (map.get(t) || 0) + 1));
      }
    });
    return [...map.entries()]
      .map(([name, count]) => ({ name, count }))
      .sort((a, b) => b.count - a.count || a.name.localeCompare(b.name, "zh"));
  }

  // ---------- 统计派生 ----------
  function stats() {
    return {
      completed: countBy(BOOKS, (b) => b.status === "completed"),
      ongoing: countBy(BOOKS, (b) => b.status === "ongoing"),
      unknown: countBy(BOOKS, (b) => b.status === "unknown"),
      archived: countBy(BOOKS, (b) => b.archived === "yes"),
      unarchived: countBy(BOOKS, (b) => b.archived === "no"),
      clouded: countBy(BOOKS, (b) => b.cloud === "yes"),
      partial: countBy(BOOKS, (b) => b.cloud === "partial"),
      none: countBy(BOOKS, (b) => b.cloud === "none"),
      authors: new Set(BOOKS.map((b) => b.author)).size,
      tags: new Set(BOOKS.flatMap((b) => b.tags)).size,
      authorDist: distBy("author"),
      tagDist: distBy("tag"),
      withIntro: countBy(BOOKS, (b) => b.intro && b.intro.trim()),
      total: BOOKS.length,
    };
  }

  // ---------- 路由 ----------
  function goto(route, patch) {
    Object.assign(state, patch || {});
    state.route = route;
    const h = route === "detail" && state.detailId ? "detail:" + state.detailId : route;
    if (location.hash !== "#" + h) location.hash = h;
    persist();
    render();
  }

  window.addEventListener("hashchange", () => {
    const r = hashRoute();
    state.detailId = hashDetailId();
    if (r !== state.route) { state.route = r; render(); }
  });

  // ---------- 骨架 ----------
  function shell(inner) {
    const navItems = NAV.map((n) =>
      `<button class="nav-item ${state.route === n.id ? "active" : ""}" data-action="nav" data-route="${n.id}">
        <span class="icon">${n.icon}</span><span>${n.label}</span>
      </button>`).join("");

    const side = `<aside class="side-nav">
      <div class="brand">NCM 2.0<small>界面原型 · 演示数据</small></div>
      ${navItems}
    </aside>`;

    const top = `<header class="topbar">
      <div class="brand">NCM 2.0</div>
      ${NAV.map((n) => `<button class="nav-item ${state.route === n.id ? "active" : ""}" data-action="nav" data-route="${n.id}">${n.label}</button>`).join("")}
      <div class="spacer"></div>
      <select class="btn small" data-action="layout" title="切换布局预览">
        ${LAYOUTS.map((l) => `<option value="${l.id}" ${state.layout === l.id ? "selected" : ""}>${l.label}</option>`).join("")}
      </select>
    </header>`;

    return `<div class="app layout-${state.layout}">
      ${state.layout === "topbar" ? top : side}
      ${state.layout === "sidebar-toolbar" ? top : ""}
      <div class="body">
        ${state.layout !== "topbar" ? "" : ""}
        <main class="page" id="page">${inner}</main>
      </div>
    </div>`;
  }

  // ---------- 页面：首页 ----------
  function pageHome() {
    const s = stats();
    const card = (label, value, filter, hint) => `
      <button class="card stat-card clickable" data-action="goto-library" data-filter='${esc(JSON.stringify(filter))}'>
        <div class="label">${label}</div>
        <div class="value">${value}</div>
        <div class="hint">${hint}</div>
      </button>`;

    const distCard = (title, total, items, key) => {
      const rows = items.map((it) => `
        <button class="dist-row" data-action="goto-library"
          data-filter='${esc(JSON.stringify({ [key]: it.name }))}'>
          <span class="dist-name">${esc(it.name)}</span>
          <span class="dist-count">${it.count}</span>
        </button>`).join("");
      return `<div class="card dist-card">
        <div class="label">${title}（${total}）</div>
        <div class="dist-list">${rows}</div>
      </div>`;
    };

    return `
      <div class="page-head">
        <div><h2>统计概览</h2><div class="sub">数字可点击进入对应资料列表（演示数据）</div></div>
      </div>
      <div class="grid cols-3">
        ${card("完结", s.completed, { status: "completed" }, "状态为完结的作品")}
        ${card("未完结", s.ongoing, { status: "ongoing" }, "仍在连载的作品")}
        ${card("未知", s.unknown, { status: "unknown" }, "完结状态待核对")}
        ${card("已归档", s.archived, { archived: "yes" }, "已有归档副本")}
        ${card("未归档", s.unarchived, { archived: "no" }, "尚无归档副本")}
        ${card("云端已备份", s.clouded, { cloud: "yes" }, "正本已上云")}
        ${card("云端部分备份", s.partial, { cloud: "partial" }, "仅部分章节备份")}
        ${card("云端未备份", s.none, { cloud: "none" }, "尚未上云")}
        ${distCard("作者", s.authors, s.authorDist, "author")}
        ${distCard("标签", s.tags, s.tagDist, "tag")}
        ${card("简介完整", s.withIntro, { intro: "yes" }, "已填写简介")}
        ${card("作品总数", s.total, {}, "演示库全部作品")}
      </div>
      <div class="section-title">分布速览</div>
      <div class="card demo-note">本页所有数字均来自内嵌演示数据，仅用于界面与交互预览；不读取正式书库，不连接任何云端账户。</div>`;
  }

  // ---------- 页面：资料列表 ----------
  function filteredBooks() {
    const l = state.lib;
    let list = BOOKS.filter((b) => {
      if (l.status !== "all" && b.status !== l.status) return false;
      if (l.archived !== "all" && b.archived !== l.archived) return false;
      if (l.cloud !== "all" && b.cloud !== l.cloud) return false;
      if (l.author !== "all" && b.author !== l.author) return false;
      if (l.tag !== "all" && !b.tags.includes(l.tag)) return false;
      if (l.introOnly === "yes" && !(b.intro && b.intro.trim())) return false;
      if (l.query) {
        const q = l.query.toLowerCase();
        const hay = (b.title + " " + b.author + " " + b.tags.join(" ")).toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
    const dir = l.sortDir === "asc" ? 1 : -1;
    list.sort((a, b) => {
      if (l.sortBy === "title") return a.title.localeCompare(b.title, "zh") * dir;
      if (l.sortBy === "author") return a.author.localeCompare(b.author, "zh") * dir;
      return String(a.updatedAt).localeCompare(String(b.updatedAt)) * dir;
    });
    return list;
  }

  function pageLibrary() {
    const l = state.lib;
    const list = filteredBooks();
    const pages = Math.max(1, Math.ceil(list.length / l.perPage));
    l.page = Math.min(l.page, pages);
    const slice = list.slice((l.page - 1) * l.perPage, l.page * l.perPage);

    const th = (key, label) => {
      const active = l.sortBy === key;
      const arrow = active ? (l.sortDir === "asc" ? "▲" : "▼") : "";
      return `<th data-action="sort" data-sort="${key}">${label} ${arrow}</th>`;
    };

    const authors = distBy("author");
    const tags = distBy("tag");
    const opt = (cur, val, label) =>
      `<option value="${esc(val)}" ${l[cur] === val ? "selected" : ""}>${esc(label)}</option>`;

    const active = [];
    if (l.status !== "all") active.push({ key: "status", label: STATUS_LABEL[l.status] });
    if (l.archived !== "all") active.push({ key: "archived", label: ARCH_LABEL[l.archived] });
    if (l.cloud !== "all") active.push({ key: "cloud", label: CLOUD_LABEL[l.cloud] });
    if (l.author !== "all") active.push({ key: "author", label: l.author });
    if (l.tag !== "all") active.push({ key: "tag", label: l.tag });
    if (l.introOnly === "yes") active.push({ key: "introOnly", label: "仅看有简介" });

    const activeBar = active.length ? `
      <div class="filter-bar">
        ${active.map((f) => `<span class="badge active-filter">${esc(f.label)}
          <button class="filter-x" data-action="clear-filter" data-key="${f.key}" title="清除该条件">×</button></span>`).join("")}
        <button class="btn ghost small" data-action="clear-filters">清除全部</button>
      </div>` : "";

    const rows = slice.map((b) => `
      <tr class="clickable" data-action="detail" data-id="${b.id}">
        <td>${esc(b.title)}</td>
        <td>${esc(b.author)}</td>
        <td><span class="badge ${b.status === "completed" ? "ok" : b.status === "ongoing" ? "info" : "warn"}">${STATUS_LABEL[b.status]}</span></td>
        <td><span class="badge ${b.archived === "yes" ? "ok" : "muted"}">${ARCH_LABEL[b.archived]}</span></td>
        <td><span class="badge ${b.cloud === "yes" ? "ok" : b.cloud === "partial" ? "warn" : "bad"}">${CLOUD_LABEL[b.cloud]}</span></td>
        <td class="muted">${esc(b.updatedAt)}</td>
      </tr>`).join("");

    return `
      <div class="page-head">
        <div><h2>资料列表</h2><div class="sub">共 ${list.length} 条（演示数据）</div></div>
      </div>
      <div class="toolbar-row">
        <input type="search" placeholder="搜索书名 / 作者 / 标签" data-action="query" value="${esc(l.query)}" />
        <select data-action="filter" data-key="status">
          <option value="all" ${l.status === "all" ? "selected" : ""}>完结状态：全部</option>
          <option value="completed" ${l.status === "completed" ? "selected" : ""}>完结</option>
          <option value="ongoing" ${l.status === "ongoing" ? "selected" : ""}>未完结</option>
          <option value="unknown" ${l.status === "unknown" ? "selected" : ""}>未知</option>
        </select>
        <select data-action="filter" data-key="archived">
          <option value="all" ${l.archived === "all" ? "selected" : ""}>归档：全部</option>
          <option value="yes" ${l.archived === "yes" ? "selected" : ""}>已归档</option>
          <option value="no" ${l.archived === "no" ? "selected" : ""}>未归档</option>
        </select>
        <select data-action="filter" data-key="cloud">
          <option value="all" ${l.cloud === "all" ? "selected" : ""}>云端：全部</option>
          <option value="yes" ${l.cloud === "yes" ? "selected" : ""}>已备份</option>
          <option value="partial" ${l.cloud === "partial" ? "selected" : ""}>部分备份</option>
          <option value="none" ${l.cloud === "none" ? "selected" : ""}>未备份</option>
        </select>
        <select data-action="filter" data-key="author">
          <option value="all" ${l.author === "all" ? "selected" : ""}>作者：全部</option>
          ${authors.map((a) => opt("author", a.name, a.name)).join("")}
        </select>
        <select data-action="filter" data-key="tag">
          <option value="all" ${l.tag === "all" ? "selected" : ""}>标签：全部</option>
          ${tags.map((t) => opt("tag", t.name, t.name)).join("")}
        </select>
      </div>
      ${activeBar}
      <div class="table-wrap">
        <table>
          <thead><tr>${th("title", "书名")}${th("author", "作者")}<th>完结</th><th>归档</th><th>云端</th><th>更新时间</th></tr></thead>
          <tbody>${rows || `<tr><td colspan="6"><div class="empty">没有匹配的演示条目</div></td></tr>`}</tbody>
        </table>
        <div class="pager">
          <button class="btn small" data-action="page" data-dir="-1" ${l.page <= 1 ? "disabled" : ""}>上一页</button>
          <span class="muted">${l.page} / ${pages}</span>
          <button class="btn small" data-action="page" data-dir="1" ${l.page >= pages ? "disabled" : ""}>下一页</button>
        </div>
      </div>`;
  }

  // ---------- 页面：详情 ----------
  function pageDetail() {
    const b = BOOKS.find((x) => x.id === state.detailId);
    if (!b) return `<div class="empty">未找到演示条目</div>`;
    return `
      <div class="page-head">
        <div><h2>${esc(b.title)}</h2><div class="sub">${esc(b.author)} · ${esc(b.source)}</div></div>
        <button class="btn ghost" data-action="back-library">← 返回列表</button>
      </div>
      <div class="card">
        <div class="detail-grid">
          <div><div class="field-label">完结状态</div><span class="badge ${b.status === "completed" ? "ok" : b.status === "ongoing" ? "info" : "warn"}">${STATUS_LABEL[b.status]}</span></div>
          <div><div class="field-label">归档状态</div><span class="badge ${b.archived === "yes" ? "ok" : "muted"}">${ARCH_LABEL[b.archived]}</span></div>
          <div><div class="field-label">云端状态</div><span class="badge ${b.cloud === "yes" ? "ok" : b.cloud === "partial" ? "warn" : "bad"}">${CLOUD_LABEL[b.cloud]}</span></div>
          <div><div class="field-label">章节 / 大小</div>${b.chapters} 章 · ${b.sizeMB} MB</div>
          <div><div class="field-label">阅读进度</div>${b.progress}%</div>
          <div><div class="field-label">最近更新</div>${esc(b.updatedAt)}</div>
        </div>
        <div><div class="field-label" style="margin-top:14px">标签</div>${b.tags.map((t) => `<span class="tag">${esc(t)}</span>`).join("")}</div>
        <div class="intro-box"><div class="field-label">简介</div>${b.intro ? esc(b.intro) : `<span class="muted">暂无简介</span>`}</div>
        <div class="toolbar-row" style="margin-top:16px">
          <button class="btn primary small" data-action="demo" data-what="下载">模拟下载</button>
          <button class="btn small" data-action="demo" data-what="归档">模拟归档</button>
          <button class="btn small" data-action="demo" data-what="云端备份">模拟云端备份</button>
          <span class="demo-note">以上均为界面演示操作，不发起真实上传 / 下载 / 删除 / 归档。</span>
        </div>
      </div>`;
  }

  // ---------- 页面：任务中心 ----------
  function pageTasks() {
    const groups = [
      ["running", "进行中"], ["queued", "排队中"], ["done", "已完成"], ["failed", "失败"],
    ];
    const card = (t) => `
      <div class="card">
        <div style="display:flex;justify-content:space-between;gap:10px">
          <div><strong>${esc(t.title)}</strong><div class="muted">${esc(t.type)} · ${esc(t.updatedAt)}</div></div>
          <span class="badge ${t.status === "done" ? "ok" : t.status === "failed" ? "bad" : t.status === "running" ? "info" : "warn"}">${TASK_LABEL[t.status]}</span>
        </div>
        <div class="progress ${t.status === "done" ? "done" : t.status === "failed" ? "failed" : ""}" style="margin:10px 0 6px"><span style="width:${t.progress}%"></span></div>
        <div class="muted">${esc(t.message)}</div>
      </div>`;
    const sections = groups.map(([k, label]) => {
      const items = TASKS.filter((t) => t.status === k);
      if (!items.length) return "";
      return `<div class="section-title">${label}（${items.length}）</div><div class="grid cols-2">${items.map(card).join("")}</div>`;
    }).join("");
    return `<div class="page-head"><div><h2>任务中心</h2><div class="sub">任务状态、进度与成功 / 失败信息（演示）</div></div></div>${sections}`;
  }

  // ---------- 页面：云端管理 ----------
  function pageCloud() {
    const cards = CLOUD.map((c) => {
      const pct = Math.round((c.usedMB / c.totalMB) * 100);
      return `<div class="card">
        <div style="display:flex;justify-content:space-between">
          <div><strong>${esc(c.name)}</strong><div class="muted">${esc(c.provider)}</div></div>
          <span class="badge ok">${c.status === "online" ? "在线（演示）" : "离线（演示）"}</span>
        </div>
        <div class="progress" style="margin:12px 0 6px"><span style="width:${pct}%"></span></div>
        <div class="muted">${c.usedMB} / ${c.totalMB} MB · ${c.files} 个文件</div>
        <div class="demo-note" style="margin-top:10px">${esc(c.note)}</div>
        <div class="toolbar-row" style="margin-top:12px">
          <button class="btn small" data-action="demo" data-what="云端同步">模拟同步</button>
          <button class="btn small" data-action="demo" data-what="查看备份">模拟查看备份</button>
        </div>
      </div>`;
    }).join("");
    return `<div class="page-head"><div><h2>云端管理</h2><div class="sub">小蓝云盘 / 缤纷云状态展示（不连接真实云端）</div></div></div>
      <div class="grid cols-2">${cards}</div>
      <div class="demo-note" style="margin-top:14px">演示口径：已完结正本归缤纷云，未完结 / 未知留小蓝过渡盘；本页按钮均为界面模拟，不执行真实上传 / 下载 / 删除 / 覆盖 / 迁移。</div>`;
  }

  // ---------- 页面：安全与审计 ----------
  function pageSecurity() {
    const granted = GRANTS.filter((g) => g.granted).length;
    const failAudit = AUDIT.filter((a) => a.result.includes("阻断")).length;
    const anomalyOpen = ANOMALIES.length;

    const grantRows = GRANTS.map((g) => `
      <tr>
        <td>${esc(g.object)}</td><td>${esc(g.scope)}</td><td>${esc(g.source)}</td>
        <td><span class="badge ${g.granted ? "ok" : "bad"}">${g.granted ? "已授权" : "未授权"}</span></td>
        <td class="muted">${esc(g.expire)}</td>
      </tr>`).join("");

    const auditRows = AUDIT.map((a) => `
      <tr>
        <td class="muted">${esc(a.time)}</td><td>${esc(a.action)}</td><td>${esc(a.source)}</td>
        <td>${esc(a.category)}</td>
        <td><span class="badge ${a.result.includes("阻断") ? "bad" : "info"}">${esc(a.result)}</span></td>
        <td class="muted">${esc(a.detail)}</td>
      </tr>`).join("");

    const anomalyRows = ANOMALIES.map((x) => `
      <tr>
        <td class="muted">${esc(x.time)}</td>
        <td><span class="badge ${x.severity === "中" ? "warn" : "muted"}">${esc(x.severity)}</span></td>
        <td>${esc(x.kind)}</td><td>${esc(x.message)}</td>
      </tr>`).join("");

    return `
      <div class="page-head"><div><h2>安全与审计</h2><div class="sub">安全概览、授权、操作记录与异常中心（演示记录）</div></div></div>
      <div class="grid cols-3">
        <div class="card stat-card"><div class="label">已授权项</div><div class="value">${granted}</div><div class="hint">演示授权清单</div></div>
        <div class="card stat-card"><div class="label">阻断待复核</div><div class="value">${failAudit}</div><div class="hint">审计记录中的失败挂起</div></div>
        <div class="card stat-card"><div class="label">未处理异常</div><div class="value">${anomalyOpen}</div><div class="hint">异常中心条目</div></div>
      </div>
      <div class="section-title">授权管理</div>
      <div class="table-wrap"><table><thead><tr><th>对象</th><th>范围</th><th>来源</th><th>状态</th><th>有效期</th></tr></thead><tbody>${grantRows}</tbody></table></div>
      <div class="section-title">操作记录（审计）</div>
      <div class="table-wrap"><table><thead><tr><th>时间</th><th>动作</th><th>来源</th><th>类别</th><th>结果</th><th>详情</th></tr></thead><tbody>${auditRows}</tbody></table></div>
      <div class="section-title">异常中心</div>
      <div class="table-wrap"><table><thead><tr><th>时间</th><th>级别</th><th>类型</th><th>描述</th></tr></thead><tbody>${anomalyRows}</tbody></table></div>
      <div class="demo-note" style="margin-top:14px">原型不绕过授权、二次确认与审计展示位；Windows 审计不可用时的 fail-closed 限制在原型中保持挂起展示，未被解除。</div>`;
  }

  // ---------- 页面：主题中心 ----------
  function pageThemes() {
    const official = Themes.OFFICIAL_THEMES.map((t) => themeCard(t, false)).join("");
    const custom = Themes.loadCustom().map((t) => themeCard(t, true)).join("");
    return `
      <div class="page-head"><div><h2>主题中心</h2><div class="sub">手动选择主题，不按时间 / 地点自动切换；可复制已有主题并自定义保存</div></div></div>
      <div class="section-title">官方主题</div>
      <div class="grid cols-3">${official}</div>
      <div class="section-title">我的自定义主题</div>
      <div class="grid cols-3">${custom || `<div class="empty">还没有自定义主题，从官方主题“复制并自定义”开始。</div>`}</div>
      <div class="toolbar-row" style="margin-top:16px">
        <button class="btn primary" data-action="new-custom">从当前主题复制并自定义</button>
      </div>`;
  }

  function themeCard(t, isCustom) {
    const p = t.palette;
    const active = state.themeId === t.id;
    return `<div class="card theme-card ${active ? "active" : ""}" data-action="pick-theme" data-id="${t.id}">
      <strong>${esc(t.name)}</strong>
      <div class="muted">${esc(t.desc || "自定义主题")}</div>
      <div class="swatch">
        <i style="background:${p.bg}" title="背景"></i>
        <i style="background:${p.panel}" title="面板"></i>
        <i style="background:${p.text}" title="文字"></i>
        <i style="background:${p.primary}" title="强调"></i>
        <i style="background:${p.border}" title="边框"></i>
      </div>
      <div class="toolbar-row">
        <button class="btn small" data-action="pick-theme" data-id="${t.id}">${active ? "当前使用" : "使用"}</button>
        <button class="btn small ghost" data-action="edit-theme" data-id="${t.id}">复制并修改</button>
        ${isCustom ? `<button class="btn small ghost" data-action="del-theme" data-id="${t.id}">删除</button>` : ""}
      </div>
    </div>`;
  }

  // ---------- 页面：设置 ----------
  function pageSettings() {
    const modeBtn = (m, label) => `
      <button class="btn ${state.mode === m ? "primary" : ""}" data-action="mode" data-mode="${m}">${label}</button>`;
    const layoutOpts = LAYOUTS.map((l) => `
      <label style="display:flex;align-items:center;gap:8px;padding:8px 0">
        <input type="radio" name="layout" value="${l.id}" ${state.layout === l.id ? "checked" : ""} data-action="layout-radio" />
        ${l.label}
      </label>`).join("");
    return `
      <div class="page-head"><div><h2>设置</h2><div class="sub">家庭 / 办公模式与视觉主题解耦，均为手动切换并本地记忆</div></div></div>
      <div class="grid cols-2">
        <div class="card">
          <div class="section-title" style="margin-top:0">使用模式（家庭 / 办公）</div>
          <div class="toolbar-row">${modeBtn("office", "办公模式")}${modeBtn("family", "家庭模式")}</div>
          <div class="demo-note">模式只记录当前工作状态，不绑定、不自动切换视觉主题；主题在“主题中心”单独选择。</div>
        </div>
        <div class="card">
          <div class="section-title" style="margin-top:0">导航布局预览</div>
          ${layoutOpts}
          <div class="demo-note">三种布局共用同一套页面与演示数据，便于直接比较；最终布局不在原型阶段替用户定死。</div>
        </div>
        <div class="card">
          <div class="section-title" style="margin-top:0">常规</div>
          <div class="muted">其余常规项（备份目录、语言、阅读器等）在后续批次接入，原型仅占位展示。</div>
        </div>
        <div class="card">
          <div class="section-title" style="margin-top:0">关于原型</div>
          <div class="muted">NCM 2.0 界面原型，纯前端演示；不读取正式书库、不连接云端、不执行真实写操作。</div>
        </div>
      </div>`;
  }

  // ---------- 主题编辑器弹窗 ----------
  function openThemeEditor(sourceId) {
    const src = Themes.findTheme(sourceId) || Themes.OFFICIAL_THEMES[0];
    state.editor = {
      id: "custom-" + Date.now(),
      name: src.name + " · 副本",
      palette: Object.assign({}, src.palette),
    };
    renderModal();
  }

  function editorField(key, label) {
    return `<div class="field"><label>${label}</label>
      <input type="color" data-action="editor-color" data-key="${key}" value="${state.editor.palette[key]}" /></div>`;
  }

  function renderModal() {
    const root = $("#modal-root");
    if (!state.editor) { root.innerHTML = ""; return; }
    const e = state.editor;
    root.innerHTML = `<div class="modal-mask" data-action="close-modal">
      <div class="modal">
        <h3>自定义主题</h3>
        <div class="field"><label>主题名称</label>
          <input id="editor-name" value="${esc(e.name)}" style="width:100%;padding:8px 10px;border:1px solid var(--border);border-radius:8px;background:var(--panel)" /></div>
        <div class="grid cols-3">
          ${editorField("bg", "背景")}
          ${editorField("panel", "面板")}
          ${editorField("text", "文字")}
          ${editorField("primary", "强调色")}
          ${editorField("border", "边框")}
          ${editorField("rowAlt", "隔行")}
        </div>
        <div class="actions">
          <button class="btn ghost" data-action="close-modal">取消</button>
          <button class="btn primary" data-action="save-theme">保存并使用</button>
        </div>
      </div></div>`;
  }

  // ---------- 渲染 ----------
  function render() {
    applyTheme();
    const page = {
      home: pageHome, library: pageLibrary, detail: pageDetail, tasks: pageTasks,
      cloud: pageCloud, security: pageSecurity, themes: pageThemes, settings: pageSettings,
    }[state.route] || pageHome;
    $("#app").innerHTML = shell(page());
    renderModal();
  }

  // ---------- 事件派发 ----------
  function toast(msg) {
    const el = document.createElement("div");
    el.className = "toast";
    el.textContent = msg;
    $("#toast-root").appendChild(el);
    setTimeout(() => el.remove(), 2200);
  }

  function applyFilterToLib(filter) {
    const l = state.lib;
    l.status = filter.status || "all";
    l.archived = filter.archived || "all";
    l.cloud = filter.cloud || "all";
    l.author = filter.author || "all";
    l.tag = filter.tag || "all";
    l.introOnly = filter.intro || "all";
    l.page = 1;
  }

  function resetFilters() {
    const l = state.lib;
    l.status = l.archived = l.cloud = l.author = l.tag = "all";
    l.introOnly = "all";
    l.query = "";
    l.page = 1;
  }

  function dispatch(ev) {
    const el = ev.target.closest("[data-action]");
    if (!el) return;
    const act = el.dataset.action;

    if (act === "nav") return goto(el.dataset.route);
    if (act === "layout") { state.layout = el.value; persist(); render(); return; }
    if (act === "layout-radio") { state.layout = el.value; persist(); render(); return; }
    if (act === "mode") { state.mode = el.dataset.mode; persist(); render(); toast("模式已切换（演示，本地记忆）"); return; }

    if (act === "goto-library") {
      applyFilterToLib(JSON.parse(el.dataset.filter || "{}"));
      return goto("library");
    }
    if (act === "detail") return goto("detail", { detailId: el.dataset.id });
    if (act === "back-library") return goto("library");

    if (act === "query") { state.lib.query = el.value; state.lib.page = 1; render(); return; }
    if (act === "filter") { state.lib[el.dataset.key] = el.value; state.lib.page = 1; render(); return; }
    if (act === "clear-filter") {
      state.lib[el.dataset.key] = "all";
      state.lib.page = 1; render(); return;
    }
    if (act === "clear-filters") { resetFilters(); render(); return; }
    if (act === "sort") {
      const key = el.dataset.sort;
      if (state.lib.sortBy === key) state.lib.sortDir = state.lib.sortDir === "asc" ? "desc" : "asc";
      else { state.lib.sortBy = key; state.lib.sortDir = "desc"; }
      render(); return;
    }
    if (act === "page") { state.lib.page += Number(el.dataset.dir); render(); return; }

    if (act === "demo") {
      toast(`演示模拟：${el.dataset.what}（未执行真实操作）`); return;
    }

    if (act === "pick-theme") { state.themeId = el.dataset.id; persist(); render(); return; }
    if (act === "new-custom") return openThemeEditor(themeBaseForNew());
    if (act === "edit-theme") return openThemeEditor(el.dataset.id);
    if (act === "del-theme") {
      Themes.removeCustomTheme(el.dataset.id);
      if (state.themeId === el.dataset.id) state.themeId = "office";
      persist(); render(); return;
    }
    if (act === "editor-color") { state.editor.palette[el.dataset.key] = el.value; applyThemeLive(); return; }
    if (act === "close-modal") {
      if (el !== ev.target) return; // 仅点击遮罩背景关闭，弹窗内部点击不关闭
      state.editor = null; applyTheme(); renderModal(); return;
    }
    if (act === "save-theme") {
      const name = $("#editor-name").value.trim() || "未命名主题";
      state.editor.name = name;
      Themes.addCustomTheme(Object.assign({}, state.editor));
      state.themeId = state.editor.id;
      state.editor = null;
      persist(); render(); toast("自定义主题已保存（仅本地演示留存）"); return;
    }
  }

  function themeBaseForNew() { return state.themeId; }
  function applyThemeLive() {
    if (!state.editor) return;
    applyPalette(state.editor.palette);
  }

  document.addEventListener("click", dispatch);
  document.addEventListener("change", dispatch);
  document.addEventListener("input", (ev) => {
    const el = ev.target.closest("[data-action='editor-color']");
    if (el) dispatch(ev);
  });

  render();
})(window);
