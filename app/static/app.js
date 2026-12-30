const TOKEN_KEY = "cs2_reminder_access_token";

// 自动推导部署子路径前缀（本地根路径为 ""，挂载在 /cs2/ 下时为 "/cs2"）
const BASE_PATH = new URL(".", window.location.href).pathname.replace(/\/$/, "");

const state = {
  token: localStorage.getItem(TOKEN_KEY) || "",
  user: null,
  teams: [],
  teamCountTotal: 0,
  upcomingMatchCount: 0,
  subscriptions: new Set(),
  matches: [],
  reminderLogs: [],
  activeTab: "matches",
  matchScope: "all",
  matchStatus: "upcoming",
  teamKeyword: "",
};

// -------------------- 通用工具 --------------------

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function parseUtcDate(isoString) {
  if (!isoString) return null;
  const normalized = /([zZ]|[+-]\d{2}:\d{2})$/.test(isoString)
    ? isoString
    : `${isoString}Z`;
  const date = new Date(normalized);
  return Number.isNaN(date.getTime()) ? null : date;
}

function formatBeijingTime(isoString) {
  const date = parseUtcDate(isoString);
  if (!date) return "—";
  return new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(date);
}

function formatCountdown(isoUtc, status) {
  if (status === "live") return { text: "正在进行", cls: "soon" };
  if (status === "finished") return { text: "已结束", cls: "past" };
  if (status === "cancelled") return { text: "已取消", cls: "past" };

  const target = parseUtcDate(isoUtc);
  if (!target) return { text: "—", cls: "" };

  const diffMs = target.getTime() - Date.now();
  const diffMin = Math.floor(diffMs / 60000);

  if (diffMin <= 0) return { text: "即将/已经开赛", cls: "soon" };
  if (diffMin < 60) return { text: `${diffMin} 分钟后开赛`, cls: diffMin <= 30 ? "soon" : "" };

  const hours = Math.floor(diffMin / 60);
  const mins = diffMin % 60;
  if (hours < 24) {
    return {
      text: mins > 0 ? `${hours} 小时 ${mins} 分钟后` : `${hours} 小时后`,
      cls: "",
    };
  }
  const days = Math.floor(hours / 24);
  const remHours = hours % 24;
  return {
    text: remHours > 0 ? `${days} 天 ${remHours} 小时后` : `${days} 天后`,
    cls: "",
  };
}

function showToast(message, type = "info") {
  const stack = document.getElementById("toast-stack");
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = message;
  stack.appendChild(el);
  window.setTimeout(() => {
    el.style.opacity = "0";
    el.style.transform = "translateY(6px)";
    el.style.transition = "opacity 0.2s, transform 0.2s";
    window.setTimeout(() => el.remove(), 220);
  }, 3200);
}

function extractErrorMessage(data, status) {
  if (data && typeof data === "object") {
    if (typeof data.detail === "string") return data.detail;
    if (Array.isArray(data.detail)) {
      return data.detail
        .map((item) => item?.msg || JSON.stringify(item))
        .join("；");
    }
  }
  return `请求失败 (HTTP ${status})`;
}

async function apiFetch(path, options = {}) {
  const headers = new Headers(options.headers || {});
  if (state.token) {
    headers.set("Authorization", `Bearer ${state.token}`);
  }
  const config = { ...options, headers };

  const url = path.startsWith("http")
    ? path
    : `${BASE_PATH}${path.startsWith("/") ? path : `/${path}`}`;
  const response = await fetch(url, config);
  if (response.status === 204) return null;

  let data = null;
  const contentType = response.headers.get("content-type") || "";
  if (contentType.includes("application/json")) {
    data = await response.json();
  } else {
    const text = await response.text();
    data = text ? { detail: text } : null;
  }

  if (!response.ok) {
    const err = new Error(extractErrorMessage(data, response.status));
    err.status = response.status;
    throw err;
  }
  return data;
}

function setToken(token) {
  state.token = token || "";
  if (state.token) {
    localStorage.setItem(TOKEN_KEY, state.token);
  } else {
    localStorage.removeItem(TOKEN_KEY);
  }
}

// -------------------- 弹窗控制 --------------------

function openModal(id) {
  const modal = document.getElementById(id);
  if (modal) modal.hidden = false;
}

function closeModal(id) {
  const modal = document.getElementById(id);
  if (modal) modal.hidden = true;
}

function switchAuthMode(mode) {
  const isLogin = mode === "login";
  document.getElementById("auth-modal-title").textContent = isLogin ? "账号登录" : "注册新账号";
  document.getElementById("login-form").hidden = !isLogin;
  document.getElementById("register-form").hidden = isLogin;
  document.querySelectorAll(".modal-tab").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.authMode === mode);
  });
}

function openAuthModal(mode = "login") {
  switchAuthMode(mode);
  openModal("auth-modal");
}

// -------------------- 数据加载 --------------------

async function loadHealth() {
  const dbPill = document.getElementById("db-status-pill");
  const redisPill = document.getElementById("redis-status-pill");
  const schPill = document.getElementById("scheduler-status-pill");

  try {
    await apiFetch("/health/db");
    dbPill.className = "status-pill ok";
    dbPill.querySelector(".status-label").textContent = "MySQL 已连接";
  } catch {
    dbPill.className = "status-pill err";
    dbPill.querySelector(".status-label").textContent = "MySQL 异常";
  }

  try {
    const r = await apiFetch("/health/redis");
    if (r.connected) {
      redisPill.className = "status-pill ok";
      redisPill.querySelector(".status-label").textContent = "Redis 已连接";
    } else if (!r.enabled) {
      redisPill.className = "status-pill";
      redisPill.querySelector(".status-label").textContent = "Redis 已关闭";
    } else {
      redisPill.className = "status-pill err";
      redisPill.querySelector(".status-label").textContent = "Redis 降级中";
    }
  } catch {
    redisPill.className = "status-pill err";
    redisPill.querySelector(".status-label").textContent = "Redis 异常";
  }

  try {
    const st = await apiFetch("/health/scheduler");
    if (st.running) {
      schPill.className = "status-pill ok";
      schPill.querySelector(".status-label").textContent = `调度器运行中 (${st.jobs.length})`;
    } else {
      schPill.className = "status-pill";
      schPill.querySelector(".status-label").textContent = st.enabled ? "调度器未运行" : "调度器已禁用";
    }
  } catch {
    schPill.className = "status-pill err";
    schPill.querySelector(".status-label").textContent = "调度器异常";
  }
}

async function loadCurrentUser() {
  if (!state.token) {
    state.user = null;
    renderAuthArea();
    return;
  }
  try {
    state.user = await apiFetch("/auth/me");
  } catch (err) {
    if (err.status === 401) {
      setToken("");
      state.user = null;
    }
  }
  renderAuthArea();
}

async function loadSubscriptions() {
  if (!state.user) {
    state.subscriptions = new Set();
    renderKPIs();
    return;
  }
  try {
    const list = await apiFetch("/subscriptions");
    state.subscriptions = new Set(list.map((item) => item.team_id));
  } catch (err) {
    showToast(`获取订阅列表失败：${err.message}`, "error");
  }
  renderKPIs();
}

async function loadTeams() {
  const params = new URLSearchParams({ limit: "100" });
  if (state.teamKeyword) {
    params.set("keyword", state.teamKeyword);
  }
  try {
    const list = await apiFetch(`/teams?${params.toString()}`);
    state.teams = list;
    if (!state.teamKeyword) {
      state.teamCountTotal = list.length;
    }
  } catch (err) {
    showToast(`获取战队列表失败：${err.message}`, "error");
    state.teams = [];
  }
  renderTeams();
  renderKPIs();
}

async function loadMatches() {
  try {
    if (state.matchScope === "mine") {
      if (!state.user) {
        state.matches = [];
        renderMatches();
        return;
      }
      const params = new URLSearchParams();
      params.set("status", state.matchStatus);
      state.matches = await apiFetch(`/matches/mine?${params.toString()}`);
    } else {
      const params = new URLSearchParams({ limit: "50" });
      if (state.matchStatus) params.set("status", state.matchStatus);
      state.matches = await apiFetch(`/matches?${params.toString()}`);
    }

    // 同步统计即将开赛的赛程总数
    if (state.matchScope === "all" && state.matchStatus === "upcoming") {
      state.upcomingMatchCount = state.matches.length;
    } else {
      const upcoming = await apiFetch("/matches?status=upcoming&limit=100");
      state.upcomingMatchCount = upcoming.length;
    }
  } catch (err) {
    showToast(`获取赛程失败：${err.message}`, "error");
    state.matches = [];
  }
  renderMatches();
  renderKPIs();
}

async function loadReminderLogs() {
  if (!state.user) {
    state.reminderLogs = [];
    renderReminders();
    renderKPIs();
    return;
  }
  try {
    state.reminderLogs = await apiFetch("/reminders/logs?limit=50");
  } catch (err) {
    showToast(`获取提醒记录失败：${err.message}`, "error");
    state.reminderLogs = [];
  }
  renderReminders();
  renderKPIs();
}

async function refreshAll() {
  await loadCurrentUser();
  await Promise.all([
    loadHealth(),
    loadSubscriptions(),
    loadTeams(),
  ]);
  await Promise.all([
    loadMatches(),
    loadReminderLogs(),
  ]);
}

// -------------------- 渲染函数 --------------------

function isAdmin() {
  return Boolean(state.user && state.user.is_admin);
}

function renderAdminControls() {
  const show = isAdmin();
  const ids = ["sync-matches-btn", "run-reminders-btn", "open-create-team-btn"];
  ids.forEach((id) => {
    const el = document.getElementById(id);
    if (el) el.hidden = !show;
  });
}

function renderAuthArea() {
  const container = document.getElementById("auth-area");
  renderAdminControls();
  if (!state.user) {
    container.innerHTML = `
      <button class="btn btn-ghost" type="button" id="open-login-btn">登录</button>
      <button class="btn btn-primary" type="button" id="open-register-btn">注册</button>
    `;
    document.getElementById("open-login-btn").addEventListener("click", () => openAuthModal("login"));
    document.getElementById("open-register-btn").addEventListener("click", () => openAuthModal("register"));
    return;
  }

  const initial = (state.user.username || "U").slice(0, 1).toUpperCase();
  container.innerHTML = `
    <div class="user-badge" title="${escapeHtml(state.user.email)}">
      <span class="user-avatar">${escapeHtml(initial)}</span>
      <span class="user-name">${escapeHtml(state.user.username)}</span>
      ${isAdmin() ? '<span class="admin-pill">ADMIN</span>' : ""}
    </div>
    <button class="btn btn-ghost btn-sm" type="button" id="logout-btn">退出</button>
  `;
  document.getElementById("logout-btn").addEventListener("click", handleLogout);
}

function renderKPIs() {
  document.getElementById("kpi-matches").textContent = String(state.upcomingMatchCount);
  document.getElementById("kpi-teams").textContent = String(state.teamCountTotal);
  document.getElementById("kpi-subs").textContent = state.user ? String(state.subscriptions.size) : "—";
  document.getElementById("kpi-subs-hint").textContent = state.user
    ? "开赛前 30 分钟自动提醒"
    : "登录后可订阅提醒";
  document.getElementById("kpi-logs").textContent = state.user ? String(state.reminderLogs.length) : "—";
}

function matchStatusLabel(status) {
  const map = {
    upcoming: "未开赛",
    live: "进行中",
    finished: "已结束",
    cancelled: "已取消",
  };
  return map[status] || status;
}

function renderMatches() {
  const container = document.getElementById("matches-container");

  if (state.matchScope === "mine" && !state.user) {
    container.innerHTML = `
      <div class="empty-state">
        <div class="empty-state-title">登录后查看你订阅战队的赛程</div>
        <p>订阅心仪的 CS2 战队后，系统会自动聚合对阵赛程并在开赛前发送提醒。</p>
        <button class="btn btn-primary" type="button" data-action="prompt-login">立即登录</button>
      </div>
    `;
    return;
  }

  if (!state.matches.length) {
    const tip = state.matchScope === "mine"
      ? "你还没有订阅战队，或订阅的战队当前没有符合条件的比赛。"
      : isAdmin()
        ? "当前筛选条件下暂无赛程，可以点击右上角「同步赛程」导入模拟数据。"
        : "当前筛选条件下暂无赛程，请稍后再来查看。";
    container.innerHTML = `
      <div class="empty-state">
        <div class="empty-state-title">暂无赛程</div>
        <p>${tip}</p>
        ${state.matchScope === "all" && isAdmin()
          ? '<button class="btn btn-secondary" type="button" data-action="sync-now">立即同步赛程</button>'
          : state.matchScope === "mine"
            ? '<button class="btn btn-secondary" type="button" data-action="goto-teams">去订阅战队</button>'
            : ""}
      </div>
    `;
    return;
  }

  container.innerHTML = state.matches
    .map((m) => {
      const subA = state.subscriptions.has(m.team_a_id);
      const subB = state.subscriptions.has(m.team_b_id);
      const isSub = subA || subB;
      const nameA = m.team_a.short_name || m.team_a.name;
      const nameB = m.team_b.short_name || m.team_b.name;
      const countdown = formatCountdown(m.start_time, m.status);

      return `
        <article class="match-card ${isSub ? "subscribed-match" : ""}">
          <div class="match-card-head">
            <div class="tournament-name" title="${escapeHtml(m.tournament_name)}">
              ${escapeHtml(m.tournament_name)}
            </div>
            <div class="match-badges">
              ${isSub ? '<span class="badge badge-sub">★ 已订阅</span>' : ""}
              <span class="badge badge-bo">BO${escapeHtml(m.bo_format)}</span>
              <span class="badge badge-${escapeHtml(m.status)}">${escapeHtml(matchStatusLabel(m.status))}</span>
            </div>
          </div>

          <div class="match-versus">
            <div class="team-side">
              <div class="team-short">
                ${subA ? '<span class="team-star" title="已订阅">★</span>' : ""}
                <span>${escapeHtml(nameA)}</span>
              </div>
              <div class="team-full">${escapeHtml(m.team_a.name)}</div>
            </div>

            <div class="vs-divider">VS</div>

            <div class="team-side right">
              <div class="team-short">
                <span>${escapeHtml(nameB)}</span>
                ${subB ? '<span class="team-star" title="已订阅">★</span>' : ""}
              </div>
              <div class="team-full">${escapeHtml(m.team_b.name)}</div>
            </div>
          </div>

          <div class="match-card-foot">
            <span class="match-time">北京时间 ${escapeHtml(formatBeijingTime(m.start_time))}</span>
            <span class="match-countdown ${countdown.cls}">${escapeHtml(countdown.text)}</span>
          </div>
        </article>
      `;
    })
    .join("");
}

function renderTeams() {
  const container = document.getElementById("teams-container");
  if (!state.teams.length) {
    container.innerHTML = `
      <div class="empty-state">
        <div class="empty-state-title">没有找到匹配的战队</div>
        <p>${state.teamKeyword ? "试试换个关键词，或者清空搜索查看全部。" : "点击右上角「+ 新增战队」或先同步赛程。"}</p>
      </div>
    `;
    return;
  }

  container.innerHTML = state.teams
    .map((t) => {
      const isSub = state.subscriptions.has(t.id);
      const shortText = (t.short_name || t.name.slice(0, 3)).slice(0, 4).toUpperCase();
      const avatarHtml = t.logo_url
        ? `<img src="${escapeHtml(t.logo_url)}" alt="${escapeHtml(t.name)}" />`
        : escapeHtml(shortText);

      return `
        <article class="team-card ${isSub ? "is-sub" : ""}">
          <div class="team-card-top">
            <div class="team-avatar">${avatarHtml}</div>
            <div class="team-meta">
              <div class="team-card-name" title="${escapeHtml(t.name)}">${escapeHtml(t.name)}</div>
              <div class="team-card-sub">
                <span>简称：${escapeHtml(t.short_name || "—")}</span>
                <span>ID #${escapeHtml(t.id)}</span>
              </div>
            </div>
          </div>

          <button
            class="btn ${isSub ? "btn-subscribed" : "btn-secondary"} btn-block"
            type="button"
            data-action="toggle-sub"
            data-team-id="${escapeHtml(t.id)}"
            data-team-name="${escapeHtml(t.short_name || t.name)}"
          >
            ${isSub ? "★ 已订阅（点击取消）" : "☆ 订阅该战队"}
          </button>
        </article>
      `;
    })
    .join("");
}

function renderReminders() {
  const container = document.getElementById("reminders-container");

  if (!state.user) {
    container.innerHTML = `
      <div class="empty-state">
        <div class="empty-state-title">登录后查看提醒记录</div>
        <p>这里会展示系统向你邮箱发送的每一条 CS2 开赛提醒及状态。</p>
        <button class="btn btn-primary" type="button" data-action="prompt-login">立即登录</button>
      </div>
    `;
    return;
  }

  if (!state.reminderLogs.length) {
    container.innerHTML = `
      <div class="empty-state">
        <div class="empty-state-title">暂无提醒发送记录</div>
        <p>先订阅 NaVi 或 FaZe，同步赛程后再点击右上角「立即扫描提醒」即可体验！</p>
      </div>
    `;
    return;
  }

  const statusText = {
    sent: "已发送",
    failed: "发送失败",
    pending: "待发送",
  };

  const rows = state.reminderLogs
    .map((log) => {
      const m = log.match;
      const a = m.team_a.short_name || m.team_a.name;
      const b = m.team_b.short_name || m.team_b.name;
      return `
        <tr>
          <td>
            <div class="cell-primary">${escapeHtml(a)} vs ${escapeHtml(b)} <span class="muted">(BO${escapeHtml(m.bo_format)})</span></div>
            <div class="cell-sub">${escapeHtml(m.tournament_name)}</div>
          </td>
          <td class="cell-mono">提前 ${escapeHtml(log.remind_before_minutes)} 分钟</td>
          <td>
            <span class="badge badge-${escapeHtml(log.status)}">${escapeHtml(statusText[log.status] || log.status)}</span>
          </td>
          <td class="cell-mono">${escapeHtml(formatBeijingTime(log.sent_at || log.created_at))}</td>
          <td>
            ${log.error_message
              ? `<div class="error-text">${escapeHtml(log.error_message)}</div>`
              : '<span class="muted">—</span>'}
          </td>
        </tr>
      `;
    })
    .join("");

  container.innerHTML = `
    <div class="table-wrap">
      <table class="data-table">
        <thead>
          <tr>
            <th>对阵与赛事</th>
            <th>提醒窗口</th>
            <th>状态</th>
            <th>发送时间 (北京时间)</th>
            <th>备注 / 错误</th>
          </tr>
        </thead>
        <tbody>${rows}</tbody>
      </table>
    </div>
  `;
}

function switchTab(tabName) {
  state.activeTab = tabName;
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    const active = btn.dataset.tab === tabName;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-selected", String(active));
  });
  document.querySelectorAll(".panel").forEach((panel) => {
    const active = panel.id === `panel-${tabName}`;
    panel.classList.toggle("active", active);
    panel.hidden = !active;
  });
}

// -------------------- 业务动作 --------------------

async function doLogin(username, password) {
  const body = new URLSearchParams({ username, password });
  const data = await apiFetch("/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body,
  });
  setToken(data.access_token);
  await refreshAll();
}

async function handleLogin(e) {
  e.preventDefault();
  const btn = document.getElementById("login-submit-btn");
  const username = document.getElementById("login-username").value.trim();
  const password = document.getElementById("login-password").value;

  btn.disabled = true;
  try {
    await doLogin(username, password);
    closeModal("auth-modal");
    e.target.reset();
    showToast(`欢迎回来，${state.user?.username || username}！`, "success");
  } catch (err) {
    showToast(err.message, "error");
  } finally {
    btn.disabled = false;
  }
}

async function handleRegister(e) {
  e.preventDefault();
  const btn = document.getElementById("register-submit-btn");
  const username = document.getElementById("register-username").value.trim();
  const email = document.getElementById("register-email").value.trim();
  const password = document.getElementById("register-password").value;

  btn.disabled = true;
  try {
    await apiFetch("/auth/register", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username, email, password }),
    });
    await doLogin(username, password);
    closeModal("auth-modal");
    e.target.reset();
    showToast("注册成功，已为你自动登录！", "success");
  } catch (err) {
    showToast(err.message, "error");
  } finally {
    btn.disabled = false;
  }
}

function handleLogout() {
  setToken("");
  state.user = null;
  state.subscriptions = new Set();
  state.reminderLogs = [];
  renderAuthArea();
  renderKPIs();
  renderTeams();
  renderMatches();
  renderReminders();
  showToast("已退出登录", "info");
}

async function handleSyncMatches() {
  const btn = document.getElementById("sync-matches-btn");
  btn.disabled = true;
  try {
    const res = await apiFetch("/matches/sync", { method: "POST" });
    showToast(
      `同步完成 (${res.source || "mock"})：获取 ${res.total_fetched} 场（新增 ${res.created}，更新 ${res.updated}，新战队 ${res.teams_created}${res.skipped ? `，跳过待定 ${res.skipped}` : ""}）`,
      "success"
    );
    await Promise.all([loadTeams(), loadMatches()]);
  } catch (err) {
    showToast(`同步失败：${err.message}`, "error");
  } finally {
    btn.disabled = false;
  }
}

async function handleRunReminders() {
  const btn = document.getElementById("run-reminders-btn");
  btn.disabled = true;
  try {
    const res = await apiFetch("/reminders/run", { method: "POST" });
    showToast(res.message || "提醒扫描任务已在后台启动", "success");
    window.setTimeout(() => loadReminderLogs(), 1500);
  } catch (err) {
    showToast(`提醒扫描失败：${err.message}`, "error");
  } finally {
    btn.disabled = false;
  }
}

async function handleToggleSubscription(teamId, teamName, buttonEl) {
  if (!state.user) {
    showToast("请先登录后再订阅战队", "info");
    openAuthModal("login");
    return;
  }

  buttonEl.disabled = true;
  const isSub = state.subscriptions.has(teamId);
  try {
    if (isSub) {
      await apiFetch(`/subscriptions/${teamId}`, { method: "DELETE" });
      state.subscriptions.delete(teamId);
      showToast(`已取消订阅 ${teamName}`, "info");
    } else {
      await apiFetch("/subscriptions", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ team_id: teamId }),
      });
      state.subscriptions.add(teamId);
      showToast(`已订阅 ${teamName}，开赛前 30 分钟将提醒你`, "success");
    }
    renderKPIs();
    renderTeams();
    await loadMatches();
  } catch (err) {
    showToast(err.message, "error");
  } finally {
    buttonEl.disabled = false;
  }
}

async function handleCreateTeam(e) {
  e.preventDefault();
  const btn = document.getElementById("create-team-submit-btn");
  const name = document.getElementById("team-name-input").value.trim();
  const shortName = document.getElementById("team-short-input").value.trim();
  const logoUrl = document.getElementById("team-logo-input").value.trim();

  const payload = { name };
  if (shortName) payload.short_name = shortName;
  if (logoUrl) payload.logo_url = logoUrl;

  btn.disabled = true;
  try {
    const team = await apiFetch("/teams", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    closeModal("create-team-modal");
    e.target.reset();
    showToast(`已添加战队：${team.name}`, "success");
    await loadTeams();
  } catch (err) {
    showToast(err.message, "error");
  } finally {
    btn.disabled = false;
  }
}

// -------------------- 事件绑定与启动 --------------------

function bindEvents() {
  document.getElementById("open-login-btn").addEventListener("click", () => openAuthModal("login"));
  document.getElementById("open-register-btn").addEventListener("click", () => openAuthModal("register"));

  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  document.querySelectorAll(".modal-tab").forEach((btn) => {
    btn.addEventListener("click", () => switchAuthMode(btn.dataset.authMode));
  });

  document.querySelectorAll("[data-close-modal]").forEach((btn) => {
    btn.addEventListener("click", () => closeModal(btn.dataset.closeModal));
  });

  document.querySelectorAll(".modal-backdrop").forEach((backdrop) => {
    backdrop.addEventListener("click", (e) => {
      if (e.target === backdrop) backdrop.hidden = true;
    });
  });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      closeModal("auth-modal");
      closeModal("create-team-modal");
    }
  });

  document.getElementById("login-form").addEventListener("submit", handleLogin);
  document.getElementById("register-form").addEventListener("submit", handleRegister);
  document.getElementById("create-team-form").addEventListener("submit", handleCreateTeam);

  document.getElementById("sync-matches-btn").addEventListener("click", handleSyncMatches);
  document.getElementById("run-reminders-btn").addEventListener("click", handleRunReminders);
  document.getElementById("refresh-matches-btn").addEventListener("click", loadMatches);
  document.getElementById("refresh-logs-btn").addEventListener("click", loadReminderLogs);
  document.getElementById("open-create-team-btn").addEventListener("click", () => openModal("create-team-modal"));

  // 赛程范围切换
  document.querySelectorAll("[data-match-scope]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.matchScope = btn.dataset.matchScope;
      document.querySelectorAll("[data-match-scope]").forEach((b) => {
        b.classList.toggle("active", b === btn);
      });
      loadMatches();
    });
  });

  // 赛程状态筛选
  document.getElementById("match-status-select").addEventListener("change", (e) => {
    state.matchStatus = e.target.value;
    loadMatches();
  });

  // 战队搜索
  const searchForm = document.getElementById("team-search-form");
  const searchInput = document.getElementById("team-search-input");
  const searchReset = document.getElementById("team-search-reset");

  searchForm.addEventListener("submit", (e) => {
    e.preventDefault();
    state.teamKeyword = searchInput.value.trim();
    searchReset.hidden = !state.teamKeyword;
    loadTeams();
  });

  searchReset.addEventListener("click", () => {
    searchInput.value = "";
    state.teamKeyword = "";
    searchReset.hidden = true;
    loadTeams();
  });

  // 事件委托：动态渲染按钮
  document.body.addEventListener("click", (e) => {
    const target = e.target.closest("[data-action]");
    if (!target) return;

    const action = target.dataset.action;
    if (action === "toggle-sub") {
      handleToggleSubscription(Number(target.dataset.teamId), target.dataset.teamName, target);
    } else if (action === "prompt-login") {
      openAuthModal("login");
    } else if (action === "sync-now") {
      handleSyncMatches();
    } else if (action === "goto-teams") {
      switchTab("teams");
    }
  });
}

document.addEventListener("DOMContentLoaded", () => {
  bindEvents();
  renderAdminControls();
  refreshAll();

  // 每 30 秒刷新一次赛程倒计时
  window.setInterval(() => {
    if (state.activeTab === "matches" && state.matches.length) {
      renderMatches();
    }
  }, 30000);
});
