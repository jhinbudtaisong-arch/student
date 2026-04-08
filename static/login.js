const loginElements = {};

document.addEventListener("DOMContentLoaded", () => {
  cacheLoginElements();
  bindLoginEvents();
  applyRoleFromQuery();
  checkExistingSession();
});

function cacheLoginElements() {
  loginElements.notice = document.getElementById("loginNotice");
  loginElements.loginForm = document.getElementById("loginForm");
  loginElements.loginRole = document.getElementById("loginRole");
  loginElements.loginUsername = document.getElementById("loginUsername");
  loginElements.loginPassword = document.getElementById("loginPassword");
  loginElements.registerForm = document.getElementById("registerForm");
  loginElements.registerRole = document.getElementById("registerRole");
  loginElements.registerDisplayName = document.getElementById("registerDisplayName");
  loginElements.registerUsername = document.getElementById("registerUsername");
  loginElements.registerPassword = document.getElementById("registerPassword");
}

function bindLoginEvents() {
  loginElements.loginForm.addEventListener("submit", handleLoginSubmit);
  loginElements.registerForm.addEventListener("submit", handleRegisterSubmit);
}

function applyRoleFromQuery() {
  const role = (new URLSearchParams(window.location.search).get("role") || "").toLowerCase();
  if (role === "teacher" || role === "student" || role === "admin") {
    loginElements.loginRole.value = role;
  }
  if (role === "teacher" || role === "student") {
    loginElements.registerRole.value = role;
  }
}

async function checkExistingSession() {
  try {
    const payload = await apiFetch("/api/auth/session");
    redirectToDashboard(payload.user.role);
  } catch (error) {
    setLoginNotice("กรอกข้อมูลเพื่อเข้าสู่ระบบ หรือส่งคำขอสมัครสมาชิกเพื่อรอ admin อนุมัติ", "connected");
  }
}

async function handleLoginSubmit(event) {
  event.preventDefault();
  try {
    setLoginNotice("กำลังเข้าสู่ระบบ...", "connected");
    const payload = await apiFetch("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({
        role: loginElements.loginRole.value,
        username: loginElements.loginUsername.value.trim(),
        password: loginElements.loginPassword.value,
      }),
    });
    redirectToDashboard(payload.user.role);
  } catch (error) {
    setLoginNotice(error.message, "disconnected");
  }
}

async function handleRegisterSubmit(event) {
  event.preventDefault();
  try {
    setLoginNotice("กำลังส่งคำขอสมัครสมาชิก...", "connected");
    const payload = await apiFetch("/api/auth/register", {
      method: "POST",
      body: JSON.stringify({
        role: loginElements.registerRole.value,
        display_name: loginElements.registerDisplayName.value.trim(),
        username: loginElements.registerUsername.value.trim(),
        password: loginElements.registerPassword.value,
      }),
    });

    loginElements.registerForm.reset();
    setLoginNotice(
      payload.message || "ส่งคำขอสมัครสมาชิกแล้ว กรุณารอ admin อนุมัติ",
      "connected"
    );
  } catch (error) {
    setLoginNotice(error.message, "disconnected");
  }
}

function redirectToDashboard(role) {
  if (role === "teacher") {
    window.location.href = "/teacher";
    return;
  }
  if (role === "student") {
    window.location.href = "/student";
    return;
  }
  window.location.href = "/admin";
}

function setLoginNotice(message, status = "connected") {
  loginElements.notice.textContent = message;
  loginElements.notice.className = `status-pill ${status}`;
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
