const STUDENT_SESSION_KEY = "korpor_student_session";
const STUDENT_VOICE_KEY = "korpor_student_voice_enabled";

const studentState = {
  roomCode: "",
  studentId: "",
  studentName: "",
  currentUser: null,
  data: null,
  selectedOptionId: "",
  socket: null,
  reconnectTimer: null,
  heartbeatTimer: null,
  voiceEnabled: true,
  voiceSupported: "speechSynthesis" in window,
  availableVoices: [],
};

const studentElements = {};

document.addEventListener("DOMContentLoaded", () => {
  cacheStudentElements();
  bindStudentEvents();
  initializeSpeech();
  bootStudentApp();
});

function cacheStudentElements() {
  studentElements.studentNotice = document.getElementById("studentNotice");
  studentElements.studentAccountName = document.getElementById("studentAccountName");
  studentElements.studentLogoutBtn = document.getElementById("studentLogoutBtn");
  studentElements.voiceToggleBtn = document.getElementById("voiceToggleBtn");
  studentElements.replayVoiceBtn = document.getElementById("replayVoiceBtn");
  studentElements.joinCard = document.getElementById("joinCard");
  studentElements.joinForm = document.getElementById("joinForm");
  studentElements.joinRoomCode = document.getElementById("joinRoomCode");
  studentElements.studentName = document.getElementById("studentName");
  studentElements.questionCard = document.getElementById("questionCard");
  studentElements.studentQuestionTitle = document.getElementById("studentQuestionTitle");
  studentElements.studentQuestionPanel = document.getElementById("studentQuestionPanel");
  studentElements.studentSummaryCard = document.getElementById("studentSummaryCard");
  studentElements.studentMetrics = document.getElementById("studentMetrics");
  studentElements.linkedTeachersPanel = document.getElementById("linkedTeachersPanel");
  studentElements.lastResultPanel = document.getElementById("lastResultPanel");
  studentElements.questionModal = document.getElementById("questionModal");
  studentElements.questionModalTitle = document.getElementById("questionModalTitle");
  studentElements.questionModalContent = document.getElementById("questionModalContent");
  studentElements.dismissModalBtn = document.getElementById("dismissModalBtn");
  studentElements.modalVoiceToggleBtn = document.getElementById("modalVoiceToggleBtn");
  studentElements.modalSpeakBtn = document.getElementById("modalSpeakBtn");
  studentElements.openQuestionBtn = document.getElementById("openQuestionBtn");
}

function bindStudentEvents() {
  studentElements.joinForm.addEventListener("submit", handleJoinSubmit);
  studentElements.studentQuestionPanel.addEventListener("click", handleQuestionPanelClick);
  studentElements.studentLogoutBtn.addEventListener("click", logoutStudent);
  studentElements.voiceToggleBtn.addEventListener("click", toggleVoicePreference);
  studentElements.modalVoiceToggleBtn.addEventListener("click", toggleVoicePreference);
  studentElements.replayVoiceBtn.addEventListener("click", replayCurrentQuestionVoice);
  studentElements.modalSpeakBtn.addEventListener("click", replayCurrentQuestionVoice);
  studentElements.dismissModalBtn.addEventListener("click", () => toggleQuestionModal(false));
  studentElements.openQuestionBtn.addEventListener("click", handleOpenQuestionFromModal);
  studentElements.questionModal.addEventListener("click", handleModalBackdropClick);
}

function initializeSpeech() {
  studentState.voiceEnabled = readVoicePreference();
  updateVoiceButtons();

  if (!studentState.voiceSupported) {
    return;
  }

  loadAvailableVoices();
  window.speechSynthesis.onvoiceschanged = loadAvailableVoices;
}

function loadAvailableVoices() {
  studentState.availableVoices = window.speechSynthesis.getVoices();
}

async function bootStudentApp() {
  const currentUser = await ensureStudentSession();
  if (!currentUser) {
    return;
  }

  const session = readStudentSession();
  const queryRoom = (new URLSearchParams(window.location.search).get("room") || "").toUpperCase();

  studentState.roomCode = queryRoom || session.roomCode || "";
  studentState.studentId = session.studentId || "";
  studentState.studentName = currentUser.display_name;

  studentElements.joinRoomCode.value = studentState.roomCode;
  studentElements.studentName.value = studentState.studentName;

  if (studentState.roomCode && studentState.studentId && (await loadStudentState())) {
    connectStudentSocket();
    return;
  }

  if (studentState.roomCode) {
    setStudentNotice("กรุณากรอกชื่อแล้วกดเข้าห้องเรียน", "disconnected");
  }

  renderStudentApp();
}

async function ensureStudentSession() {
  try {
    const payload = await apiFetch("/api/auth/session");
    if (payload.user.role !== "student") {
      window.location.href = payload.user.role === "teacher" ? "/teacher" : "/login?role=student";
      return null;
    }
    studentState.currentUser = payload.user;
    studentState.studentName = payload.user.display_name;
    studentElements.studentAccountName.textContent = payload.user.display_name;
    studentElements.studentName.value = payload.user.display_name;
    return payload.user;
  } catch (error) {
    window.location.href = "/login?role=student";
    return null;
  }
}

async function handleJoinSubmit(event) {
  event.preventDefault();

  const roomCode = studentElements.joinRoomCode.value.trim().toUpperCase();
  const name = (studentState.currentUser?.display_name || studentElements.studentName.value || "").trim();

  if (!roomCode) {
    setStudentNotice("กรุณากรอกรหัสห้องให้ครบ", "disconnected");
    return;
  }

  try {
    setStudentNotice("กำลังเข้าห้องเรียน...", "connected");
    const response = await apiFetch(`/api/rooms/${encodeURIComponent(roomCode)}/students`, {
      method: "POST",
      body: JSON.stringify({ name }),
    });

    studentState.roomCode = roomCode;
    studentState.studentId = response.student.id;
    studentState.studentName = response.student.name;
    persistStudentSession();
    ingestStudentState(response.state);
    renderStudentApp();
    connectStudentSocket();
    setStudentNotice(`เข้าห้อง ${roomCode} เรียบร้อยแล้ว`, "connected");
  } catch (error) {
    setStudentNotice(error.message, "disconnected");
  }
}

async function loadStudentState() {
  if (!studentState.roomCode || !studentState.studentId) {
    return false;
  }

  try {
    const payload = await apiFetch(
      `/api/rooms/${encodeURIComponent(studentState.roomCode)}/state?role=student&student_id=${encodeURIComponent(
        studentState.studentId
      )}`
    );
    ingestStudentState(payload);
    return true;
  } catch (error) {
    clearStudentSession(false);
    setStudentNotice("เซสชันเดิมไม่พร้อมใช้งาน กรุณาเข้าห้องใหม่", "disconnected");
    return false;
  }
}

function connectStudentSocket() {
  if (!studentState.roomCode || !studentState.studentId) {
    return;
  }

  closeStudentSocket();

  const wsUrl = buildWebSocketUrl(
    `/ws/${encodeURIComponent(studentState.roomCode)}?role=student&student_id=${encodeURIComponent(
      studentState.studentId
    )}`
  );
  const socket = new WebSocket(wsUrl);
  studentState.socket = socket;

  socket.addEventListener("open", () => {
    setStudentNotice(`เชื่อมต่อห้อง ${studentState.roomCode} แล้ว`, "connected");
    clearTimeout(studentState.reconnectTimer);
    studentState.heartbeatTimer = window.setInterval(() => {
      if (socket.readyState === WebSocket.OPEN) {
        socket.send("ping");
      }
    }, 15000);
  });

  socket.addEventListener("message", (event) => {
    const payload = JSON.parse(event.data);
    if (payload.type === "room_state") {
      ingestStudentState(payload.payload);
    }
  });

  socket.addEventListener("close", () => {
    if (socket.codexManualClose) {
      return;
    }
    window.clearInterval(studentState.heartbeatTimer);
    studentState.heartbeatTimer = null;
    setStudentNotice("ขาดการเชื่อมต่อ กำลังพยายามกลับเข้าห้อง...", "disconnected");
    studentState.reconnectTimer = window.setTimeout(connectStudentSocket, 1800);
  });
}

function closeStudentSocket() {
  if (studentState.socket) {
    studentState.socket.codexManualClose = true;
    studentState.socket.close();
    studentState.socket = null;
  }
  window.clearInterval(studentState.heartbeatTimer);
  window.clearTimeout(studentState.reconnectTimer);
  studentState.heartbeatTimer = null;
  studentState.reconnectTimer = null;
}

function ingestStudentState(payload) {
  const previousQuestionId = studentState.data?.active_question?.id || "";
  studentState.data = payload;

  const currentQuestion = payload.active_question;
  const currentQuestionId = currentQuestion?.id || "";

  if (currentQuestion?.submitted) {
    studentState.selectedOptionId = currentQuestion.selected_option_id || "";
  } else if (previousQuestionId !== currentQuestionId) {
    studentState.selectedOptionId = "";
  }

  if (!currentQuestion) {
    toggleQuestionModal(false);
  }

  persistStudentSession();
  renderStudentApp();
  maybeAnnounceNewQuestion(currentQuestion);
}

async function logoutStudent() {
  stopSpeaking();
  try {
    await apiFetch("/api/auth/logout", { method: "POST" });
  } catch (error) {
    // Ignore logout request errors and still leave the page.
  }
  closeStudentSocket();
  clearStudentSession(true);
  window.location.href = "/login?role=student";
}

function maybeAnnounceNewQuestion(question) {
  if (!question || !studentState.studentId) {
    return;
  }

  const announcedQuestionId = readAnnouncedQuestionId();
  if (announcedQuestionId === question.id) {
    return;
  }

  persistAnnouncedQuestionId(question.id);
  renderQuestionModal(question);
  toggleQuestionModal(true);
  setStudentNotice("ครูส่งคำถามใหม่แล้ว", "connected");
  speakQuestion(question);
}

async function handleQuestionPanelClick(event) {
  const optionButton = event.target.closest("[data-option-id]");
  if (optionButton) {
    const question = studentState.data?.active_question;
    if (!question || question.submitted) {
      return;
    }
    studentState.selectedOptionId = optionButton.dataset.optionId || "";
    renderQuestionCard();
    return;
  }

  const submitButton = event.target.closest("#submitAnswerBtn");
  if (submitButton) {
    await submitCurrentAnswer();
  }
}

async function submitCurrentAnswer() {
  const question = studentState.data?.active_question;
  if (!question) {
    setStudentNotice("ตอนนี้ยังไม่มีคำถามให้ตอบ", "disconnected");
    return;
  }

  if (!studentState.selectedOptionId) {
    setStudentNotice("กรุณาเลือกคำตอบก่อนส่ง", "disconnected");
    return;
  }

  try {
    setStudentNotice("กำลังส่งคำตอบ...", "connected");
    await apiFetch(
      `/api/rooms/${encodeURIComponent(studentState.roomCode)}/questions/${question.id}/answers`,
      {
        method: "POST",
        body: JSON.stringify({
          student_id: studentState.studentId,
          option_id: studentState.selectedOptionId,
        }),
      }
    );
    toggleQuestionModal(false);
    setStudentNotice("ส่งคำตอบแล้ว รอครูสรุปผล", "connected");
  } catch (error) {
    setStudentNotice(error.message, "disconnected");
  }
}

function renderStudentApp() {
  const joined = Boolean(studentState.studentId && studentState.roomCode);
  studentElements.joinCard.classList.toggle("is-hidden", joined);
  studentElements.questionCard.classList.toggle("is-hidden", !joined);
  studentElements.studentSummaryCard.classList.toggle("is-hidden", !joined);
  studentElements.studentName.value = studentState.currentUser?.display_name || studentState.studentName;

  renderQuestionCard();
  renderStudentSummary();
  updateVoiceButtons();
}

function renderQuestionCard() {
  const question = studentState.data?.active_question;

  if (!studentState.studentId) {
    studentElements.studentQuestionTitle.textContent = "รอครูส่งคำถาม";
    studentElements.studentQuestionPanel.className = "empty-state";
    studentElements.studentQuestionPanel.textContent = "เมื่อเข้าห้องแล้ว คำถามจากครูจะปรากฏตรงนี้";
    return;
  }

  if (!question) {
    studentElements.studentQuestionTitle.textContent = "ยังไม่มีคำถามใหม่";
    studentElements.studentQuestionPanel.className = "empty-state";
    studentElements.studentQuestionPanel.textContent = "ตอนนี้ยังไม่มีคำถามที่เปิดอยู่ รอครูส่งคำถามถัดไป";
    return;
  }

  studentElements.studentQuestionTitle.textContent = `คำถามคะแนน ${question.points}`;

  const choices = question.options
    .map(
      (option) => `
        <button
          type="button"
          class="choice-card ${studentState.selectedOptionId === option.id ? "is-selected" : ""}"
          data-option-id="${escapeHtml(option.id)}"
          ${question.submitted ? "disabled" : ""}
        >
          <span class="option-letter">${escapeHtml(option.label)}</span>
          <span class="choice-text">
            <strong>${escapeHtml(option.text)}</strong>
            <span class="helper-text">ตัวเลือก ${escapeHtml(option.label)}</span>
          </span>
        </button>
      `
    )
    .join("");

  const answerStatus = question.submitted
    ? `
        <span class="answer-chip">คุณตอบ ${escapeHtml(question.selected_option_label)}. ${escapeHtml(
          question.selected_option_text
        )}</span>
        <span class="answer-chip pending">รอครูปิดคำถาม</span>
      `
    : `
        <button id="submitAnswerBtn" class="button button-primary" type="button">
          ยืนยันคำตอบ
        </button>
      `;

  studentElements.studentQuestionPanel.className = "question-panel";
  studentElements.studentQuestionPanel.innerHTML = `
    <div class="question-head">
      <div>
        <p class="question-caption">
          ห้อง ${escapeHtml(studentState.roomCode)} • ${escapeHtml(question.audience_label || "ทั้งห้อง")}
        </p>
        <h3 class="question-title">${escapeHtml(question.prompt)}</h3>
        ${renderStudentTagChips(question.tags || [])}
      </div>
    </div>
    <div class="choice-grid">${choices}</div>
    <div class="answer-actions">
      ${answerStatus}
      <span class="answer-chip">${studentState.voiceEnabled ? "เสียงเอไอเปิดอยู่" : "เสียงเอไอปิดอยู่"}</span>
    </div>
  `;
}

function renderStudentSummary() {
  const summary = studentState.data?.student;
  const lastResult = studentState.data?.last_result;
  const linkedTeachers = studentState.data?.linked_teachers || [];

  if (!summary) {
    studentElements.studentMetrics.innerHTML = `<div class="empty-state">ยังไม่มีข้อมูลคะแนน</div>`;
    studentElements.linkedTeachersPanel.innerHTML = "Teachers linked to this account will appear here.";
    studentElements.lastResultPanel.className = "empty-state";
    studentElements.lastResultPanel.textContent = "ยังไม่มีผลการตอบล่าสุด";
    return;
  }

  const metrics = [
    ["ชื่อ", summary.name],
    ["กลุ่ม", summary.group_label || "-"],
    ["คะแนนรวม", summary.total_score],
    ["ตอบถูก", summary.correct_count],
    ["ตอบผิด", summary.wrong_count],
    ["ความแม่นยำ", `${summary.accuracy}%`],
  ];

  studentElements.studentMetrics.innerHTML = metrics
    .map(
      ([label, value]) => `
        <article class="metric-card">
          <span class="metric-label">${escapeHtml(label)}</span>
          <strong class="metric-value">${escapeHtml(String(value))}</strong>
        </article>
      `
    )
    .join("");

  if (!linkedTeachers.length) {
    studentElements.linkedTeachersPanel.innerHTML = `<div class="empty-state">ยังไม่มีครูที่เชื่อมกับบัญชีนี้</div>`;
  } else {
    studentElements.linkedTeachersPanel.innerHTML = linkedTeachers
      .map(
        (teacher) => `
          <article class="history-item history-item-vertical">
            <div>
              <strong>${escapeHtml(teacher.display_name)}</strong>
              <div class="history-meta">
                <span>@${escapeHtml(teacher.username)}</span>
                <span>ห้องล่าสุด ${escapeHtml(teacher.last_room_code || "-")}</span>
              </div>
            </div>
          </article>
        `
      )
      .join("");
  }

  if (!lastResult) {
    studentElements.lastResultPanel.className = "empty-state";
    studentElements.lastResultPanel.textContent = "ครูยังไม่ได้ปิดคำถามล่าสุด หรือยังไม่มีผลให้แสดง";
    return;
  }

  studentElements.lastResultPanel.className = "last-result-card";
  studentElements.lastResultPanel.innerHTML = `
    <div class="question-head">
      <div>
        <p class="question-caption">ผลล่าสุด</p>
        <h3 class="question-title">${escapeHtml(lastResult.question_prompt)}</h3>
      </div>
      <span class="status-badge ${lastResult.is_correct ? "correct" : "wrong"}">
        ${lastResult.is_correct ? "ตอบถูก" : "ตอบผิด"}
      </span>
    </div>
    <div class="question-summary">
      <span class="answer-chip">คุณเลือก ${escapeHtml(lastResult.selected_option_label)}. ${escapeHtml(
        lastResult.selected_option_text
      )}</span>
      <span class="answer-chip">เฉลย ${escapeHtml(lastResult.correct_option_label)}. ${escapeHtml(
        lastResult.correct_option_text
      )}</span>
      <span class="answer-chip">ได้ ${lastResult.score_awarded} คะแนน</span>
    </div>
  `;
}

function renderQuestionModal(question) {
  studentElements.questionModalTitle.textContent = `มีคำถามใหม่ คะแนน ${question.points}`;
  studentElements.questionModalContent.innerHTML = `
    <p class="question-caption">
      ห้อง ${escapeHtml(studentState.roomCode)} • ${escapeHtml(question.audience_label || "ทั้งห้อง")}
    </p>
    <h3 class="modal-question-title">${escapeHtml(question.prompt)}</h3>
    ${renderStudentTagChips(question.tags || [])}
    <div class="modal-option-list">
      ${question.options
        .map(
          (option) => `
            <div class="modal-option-item">
              <span class="option-letter">${escapeHtml(option.label)}</span>
              <div class="choice-text">
                <strong>${escapeHtml(option.text)}</strong>
                <span class="helper-text">เตรียมเลือกคำตอบ ${escapeHtml(option.label)}</span>
              </div>
            </div>
          `
        )
        .join("")}
    </div>
    <div class="question-summary">
      <span class="answer-chip">ระบบจะเด้งคำถามขึ้นทันทีเมื่อครูส่งมา</span>
      <span class="answer-chip ${studentState.voiceEnabled ? "" : "pending"}">
        ${studentState.voiceEnabled ? "เสียงเอไอเปิดอยู่" : "เสียงเอไอปิดอยู่"}
      </span>
    </div>
  `;
}

function renderStudentTagChips(tags) {
  if (!tags?.length) {
    return "";
  }

  return `
    <div class="tag-list">
      ${tags
        .map((tag) => `<span class="tag-chip">${escapeHtml(tag)}</span>`)
        .join("")}
    </div>
  `;
}

function toggleQuestionModal(visible) {
  studentElements.questionModal.classList.toggle("is-hidden", !visible);
  studentElements.questionModal.setAttribute("aria-hidden", String(!visible));
  document.body.classList.toggle("modal-open", visible);

  if (!visible) {
    return;
  }

  studentElements.openQuestionBtn.focus();
}

function handleOpenQuestionFromModal() {
  toggleQuestionModal(false);
  studentElements.questionCard.scrollIntoView({ behavior: "smooth", block: "start" });
}

function handleModalBackdropClick(event) {
  if (event.target === studentElements.questionModal) {
    toggleQuestionModal(false);
  }
}

function toggleVoicePreference() {
  if (!studentState.voiceSupported) {
    setStudentNotice("เบราว์เซอร์นี้ไม่รองรับเสียงเอไอ", "disconnected");
    return;
  }

  studentState.voiceEnabled = !studentState.voiceEnabled;
  localStorage.setItem(STUDENT_VOICE_KEY, String(studentState.voiceEnabled));

  if (!studentState.voiceEnabled) {
    stopSpeaking();
    setStudentNotice("ปิดเสียงเอไอแล้ว", "connected");
  } else {
    setStudentNotice("เปิดเสียงเอไอแล้ว", "connected");
    if (studentState.data?.active_question) {
      speakQuestion(studentState.data.active_question);
    }
  }

  renderStudentApp();
  if (studentState.data?.active_question) {
    renderQuestionModal(studentState.data.active_question);
  }
}

function replayCurrentQuestionVoice() {
  const question = studentState.data?.active_question;
  if (!question) {
    setStudentNotice("ตอนนี้ยังไม่มีคำถามให้ระบบอ่าน", "disconnected");
    return;
  }

  if (!studentState.voiceEnabled) {
    setStudentNotice("เปิดเสียงเอไอก่อนแล้วค่อยสั่งอ่านซ้ำ", "disconnected");
    return;
  }

  speakQuestion(question);
  setStudentNotice("กำลังอ่านคำถามอีกครั้ง", "connected");
}

function speakQuestion(question) {
  if (!studentState.voiceSupported || !studentState.voiceEnabled || !question) {
    return;
  }

  stopSpeaking();
  const utterance = new SpeechSynthesisUtterance(buildSpeechText(question));
  const selectedVoice = selectVoice();
  if (selectedVoice) {
    utterance.voice = selectedVoice;
    utterance.lang = selectedVoice.lang;
  } else {
    utterance.lang = "th-TH";
  }
  utterance.rate = 0.96;
  utterance.pitch = 1.02;
  window.speechSynthesis.speak(utterance);
}

function stopSpeaking() {
  if (!studentState.voiceSupported) {
    return;
  }
  window.speechSynthesis.cancel();
}

function selectVoice() {
  if (!studentState.availableVoices.length) {
    return null;
  }

  return (
    studentState.availableVoices.find((voice) => voice.lang.toLowerCase().startsWith("th")) ||
    studentState.availableVoices.find((voice) => voice.name.toLowerCase().includes("thai")) ||
    studentState.availableVoices[0]
  );
}

function buildSpeechText(question) {
  const optionsText = question.options
    .map((option) => `ข้อ ${option.label} ${option.text}`)
    .join(". ");
  return `ครูส่งคำถามใหม่ ${question.prompt}. ${optionsText}. กรุณาเลือกคำตอบที่ถูกต้อง`;
}

function updateVoiceButtons() {
  const currentQuestion = studentState.data?.active_question;
  const hasQuestion = Boolean(currentQuestion);

  if (!studentState.voiceSupported) {
    studentElements.voiceToggleBtn.textContent = "ไม่มีเสียงเอไอ";
    studentElements.modalVoiceToggleBtn.textContent = "ไม่มีเสียงเอไอ";
    studentElements.voiceToggleBtn.disabled = true;
    studentElements.modalVoiceToggleBtn.disabled = true;
    studentElements.replayVoiceBtn.disabled = true;
    studentElements.modalSpeakBtn.disabled = true;
    return;
  }

  const toggleLabel = studentState.voiceEnabled ? "ปิดเสียงเอไอ" : "เปิดเสียงเอไอ";
  studentElements.voiceToggleBtn.textContent = toggleLabel;
  studentElements.modalVoiceToggleBtn.textContent = toggleLabel;
  studentElements.voiceToggleBtn.disabled = false;
  studentElements.modalVoiceToggleBtn.disabled = false;
  studentElements.replayVoiceBtn.disabled = !studentState.voiceEnabled || !hasQuestion;
  studentElements.modalSpeakBtn.disabled = !studentState.voiceEnabled || !hasQuestion;
}

function readStudentSession() {
  try {
    return JSON.parse(localStorage.getItem(STUDENT_SESSION_KEY) || "{}");
  } catch (error) {
    return {};
  }
}

function persistStudentSession() {
  localStorage.setItem(
    STUDENT_SESSION_KEY,
    JSON.stringify({
      roomCode: studentState.roomCode,
      studentId: studentState.studentId,
      studentName: studentState.studentName || studentState.data?.student?.name || "",
    })
  );
}

function clearStudentSession(resetRoom = true) {
  const roomCode = resetRoom ? "" : studentState.roomCode;
  const studentName = resetRoom ? "" : studentState.studentName;

  studentState.roomCode = roomCode;
  studentState.studentId = "";
  studentState.studentName = studentName;
  studentState.data = null;
  studentState.selectedOptionId = "";

  if (resetRoom) {
    localStorage.removeItem(STUDENT_SESSION_KEY);
  } else {
    persistStudentSession();
  }
}

function readVoicePreference() {
  const stored = localStorage.getItem(STUDENT_VOICE_KEY);
  if (stored === null) {
    return true;
  }
  return stored === "true";
}

function getAnnouncementStorageKey() {
  if (!studentState.roomCode || !studentState.studentId) {
    return "";
  }
  return `korpor_student_announced_${studentState.roomCode}_${studentState.studentId}`;
}

function readAnnouncedQuestionId() {
  const key = getAnnouncementStorageKey();
  return key ? localStorage.getItem(key) || "" : "";
}

function persistAnnouncedQuestionId(questionId) {
  const key = getAnnouncementStorageKey();
  if (!key) {
    return;
  }
  localStorage.setItem(key, questionId);
}

function setStudentNotice(message, status = "connected") {
  studentElements.studentNotice.textContent = message;
  studentElements.studentNotice.className = `status-pill ${status}`;
}

function buildWebSocketUrl(path) {
  const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${protocol}//${window.location.host}${path}`;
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
      window.location.href = "/login?role=student";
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

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}
