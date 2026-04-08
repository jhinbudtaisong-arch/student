const adminState = {
  currentUser: null,
  data: null,
  refreshTimer: null,
};

const adminElements = {};

document.addEventListener("DOMContentLoaded", () => {
  cacheAdminElements();
  bindAdminEvents();
  bootAdminApp();
});

function cacheAdminElements() {
  adminElements.adminAccountName = document.getElementById("adminAccountName");
  adminElements.adminNotice = document.getElementById("adminNotice");
  adminElements.adminMetrics = document.getElementById("adminMetrics");
  adminElements.pendingUsersBody = document.getElementById("pendingUsersBody");
  adminElements.recentUsersBody = document.getElementById("recentUsersBody");
  adminElements.refreshAdminBtn = document.getElementById("refreshAdminBtn");
  adminElements.adminLogoutBtn = document.getElementById("adminLogoutBtn");
}

function bindAdminEvents() {
  adminElements.refreshAdminBtn.addEventListener("click", loadAdminState);
  adminElements.adminLogoutBtn.addEventListener("click", logoutAdmin);
  adminElements.pendingUsersBody.addEventListener("click", handleAdminAction);
}

async function bootAdminApp() {
  const currentUser = await ensureAdminSession();
  if (!currentUser) {
    return;
  }
  await loadAdminState();
  adminState.refreshTimer = window.setInterval(loadAdminState, 20000);
}

async function ensureAdminSession() {
  try {
    const payload = await apiFetch("/api/auth/session");
    if (payload.user.role !== "admin") {
      window.location.href = payload.user.role === "teacher" ? "/teacher" : "/student";
      return null;
    }
    adminState.currentUser = payload.user;
    adminElements.adminAccountName.textContent = payload.user.display_name;
    return payload.user;
  } catch (error) {
    window.location.href = "/login?role=admin";
    return null;
  }
}

async function loadAdminState() {
  try {
    setAdminNotice("กำลังโหลดข้อมูลผู้ใช้งาน...", "connected");
    adminState.data = await apiFetch("/api/admin/state");
    renderAdminApp();
    setAdminNotice("ข้อมูลผู้ใช้งานล่าสุดพร้อมแล้ว", "connected");
  } catch (error) {
    setAdminNotice(error.message, "disconnected");
  }
}

async function handleAdminAction(event) {
  const button = event.target.closest("[data-admin-action][data-user-id]");
  if (!button) {
    return;
  }

  const action = button.dataset.adminAction;
  const userId = button.dataset.userId;
  const endpoint =
    action === "approve"
      ? `/api/admin/users/${encodeURIComponent(userId)}/approve`
      : `/api/admin/users/${encodeURIComponent(userId)}/reject`;

  try {
    setAdminNotice(action === "approve" ? "กำลังอนุมัติสมาชิก..." : "กำลังปฏิเสธคำขอ...", "connected");
    const payload = await apiFetch(endpoint, { method: "POST" });
    adminState.data = payload.state;
    renderAdminApp();
    setAdminNotice(action === "approve" ? "อนุมัติสมาชิกแล้ว" : "ปฏิเสธคำขอแล้ว", "connected");
  } catch (error) {
    setAdminNotice(error.message, "disconnected");
  }
}

async function logoutAdmin() {
  try {
    await apiFetch("/api/auth/logout", { method: "POST" });
  } catch (error) {
    // Ignore logout failure and continue.
  }
  window.clearInterval(adminState.refreshTimer);
  window.location.href = "/login?role=admin";
}

function renderAdminApp() {
  renderAdminMetrics();
  renderPendingUsers();
  renderRecentUsers();
}

function renderAdminMetrics() {
  const summary = adminState.data?.summary;
  if (!summary) {
    adminElements.adminMetrics.innerHTML = `<div class="empty-state">ยังไม่มีข้อมูลผู้ใช้งาน</div>`;
    return;
  }

  const cards = [
    ["ผู้ใช้ทั้งหมด", summary.total_users],
    ["รออนุมัติ", summary.pending_users],
    ["อนุมัติแล้ว", summary.approved_users],
    ["ไม่อนุมัติ", summary.rejected_users],
    ["ครู", summary.teachers],
    ["นักเรียน", summary.students],
  ];

  adminElements.adminMetrics.innerHTML = cards
    .map(
      ([label, value]) => `
        <article class="metric-card">
          <span class="metric-label">${escapeHtml(label)}</span>
          <strong class="metric-value">${escapeHtml(String(value))}</strong>
        </article>
      `
    )
    .join("");
}

function renderPendingUsers() {
  const pendingUsers = adminState.data?.pending_users || [];
  if (!pendingUsers.length) {
    adminElements.pendingUsersBody.innerHTML = `
      <tr>
        <td colspan="5" class="table-empty">ยังไม่มีคำขอสมัครที่รออนุมัติ</td>
      </tr>
    `;
    return;
  }

  adminElements.pendingUsersBody.innerHTML = pendingUsers
    .map(
      (user) => `
        <tr>
          <td>${escapeHtml(user.display_name)}</td>
          <td>${escapeHtml(user.username)}</td>
          <td>${escapeHtml(getRoleLabel(user.role))}</td>
          <td>${escapeHtml(formatDateTime(user.created_at))}</td>
          <td>
            <div class="admin-action-row">
              <button class="mini-button" type="button" data-admin-action="approve" data-user-id="${escapeHtml(user.id)}">อนุมัติ</button>
              <button class="mini-button mini-button-danger" type="button" data-admin-action="reject" data-user-id="${escapeHtml(user.id)}">ไม่อนุมัติ</button>
            </div>
          </td>
        </tr>
      `
    )
    .join("");
}

function renderRecentUsers() {
  const recentUsers = adminState.data?.recent_users || [];
  if (!recentUsers.length) {
    adminElements.recentUsersBody.innerHTML = `
      <tr>
        <td colspan="5" class="table-empty">ยังไม่มีข้อมูลสมาชิก</td>
      </tr>
    `;
    return;
  }

  adminElements.recentUsersBody.innerHTML = recentUsers
    .map(
      (user) => `
        <tr>
          <td>${escapeHtml(user.display_name)}</td>
          <td>${escapeHtml(user.username)}</td>
          <td>${escapeHtml(getRoleLabel(user.role))}</td>
          <td>
            <span class="status-badge ${getApprovalMeta(user.approval_status).className}">
              ${escapeHtml(getApprovalMeta(user.approval_status).label)}
            </span>
          </td>
          <td>${escapeHtml(user.reviewed_at ? formatDateTime(user.reviewed_at) : "-")}</td>
        </tr>
      `
    )
    .join("");
}

function getRoleLabel(role) {
  if (role === "teacher") {
    return "ครู";
  }
  if (role === "student") {
    return "นักเรียน";
  }
  return "Admin";
}

function getApprovalMeta(status) {
  if (status === "approved") {
    return { label: "อนุมัติแล้ว", className: "correct" };
  }
  if (status === "rejected") {
    return { label: "ไม่อนุมัติ", className: "wrong" };
  }
  return { label: "รออนุมัติ", className: "waiting" };
}

function setAdminNotice(message, status = "connected") {
  adminElements.adminNotice.textContent = message;
  adminElements.adminNotice.className = `status-pill ${
    status === "connected" ? "connected" : "disconnected"
  }`;
}

async function apiFetch(url, options = {}) {
  const response = await fetch(url, {
    headers: {
      "Content-Type": "application/json",
      ...(options.headers || {}),
    },
    credentials: "same-origin",
    ...options,
  });

  if (!response.ok) {
    if (response.status === 401) {
      window.location.href = "/login?role=admin";
      throw new Error("กรุณาเข้าสู่ระบบใหม่");
    }
    let message = "เกิดข้อผิดพลาดจากเซิร์ฟเวอร์";
    try {
      const payload = await response.json();
      message = normalizeErrorMessage(payload.detail || payload.message || message);
    } catch (error) {
      message = `คำขอล้มเหลว (${response.status})`;
    }
    throw new Error(message);
  }

  return response.json();
}

function normalizeErrorMessage(message) {
  if (typeof message !== "string") {
    return "เกิดข้อผิดพลาดที่ไม่ทราบสาเหตุ";
  }
  return message.replace(/^'+|'+$/g, "").replace(/^"+|"+$/g, "");
}

function formatDateTime(value) {
  if (!value) {
    return "-";
  }

  return new Intl.DateTimeFormat("th-TH", {
    dateStyle: "short",
    timeStyle: "short",
  }).format(new Date(value));
}

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}
