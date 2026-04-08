const TEACHER_ROOM_KEY = "korpor_teacher_room";

const teacherState = {
  roomCode: "",
  data: null,
  currentUser: null,
  socket: null,
  reconnectTimer: null,
  heartbeatTimer: null,
  selectedStudentId: "",
  selectedTargetStudentIds: [],
  draggedStudentId: "",
  resizeTimer: null,
};

const teacherElements = {};

document.addEventListener("DOMContentLoaded", () => {
  cacheTeacherElements();
  bindTeacherEvents();
  bootTeacherApp();
});

function cacheTeacherElements() {
  teacherElements.roomCode = document.getElementById("roomCode");
  teacherElements.teacherAccountName = document.getElementById("teacherAccountName");
  teacherElements.joinLink = document.getElementById("joinLink");
  teacherElements.teacherNotice = document.getElementById("teacherNotice");
  teacherElements.newRoomBtn = document.getElementById("newRoomBtn");
  teacherElements.exportBtn = document.getElementById("exportBtn");
  teacherElements.teacherLogoutBtn = document.getElementById("teacherLogoutBtn");
  teacherElements.copyRoomBtn = document.getElementById("copyRoomBtn");
  teacherElements.copyLinkBtn = document.getElementById("copyLinkBtn");
  teacherElements.questionForm = document.getElementById("questionForm");
  teacherElements.questionPrompt = document.getElementById("questionPrompt");
  teacherElements.optionA = document.getElementById("optionA");
  teacherElements.optionB = document.getElementById("optionB");
  teacherElements.optionC = document.getElementById("optionC");
  teacherElements.optionD = document.getElementById("optionD");
  teacherElements.correctIndex = document.getElementById("correctIndex");
  teacherElements.questionPoints = document.getElementById("questionPoints");
  teacherElements.questionTags = document.getElementById("questionTags");
  teacherElements.questionSchedule = document.getElementById("questionSchedule");
  teacherElements.questionAudienceType = document.getElementById("questionAudienceType");
  teacherElements.questionTargetGroupField = document.getElementById("questionTargetGroupField");
  teacherElements.questionTargetGroup = document.getElementById("questionTargetGroup");
  teacherElements.questionTargetStudentsField = document.getElementById("questionTargetStudentsField");
  teacherElements.questionTargetStudents = document.getElementById("questionTargetStudents");
  teacherElements.closeQuestionBtn = document.getElementById("closeQuestionBtn");
  teacherElements.currentQuestionPanel = document.getElementById("currentQuestionPanel");
  teacherElements.analyticsGrid = document.getElementById("analyticsGrid");
  teacherElements.studentRoster = document.getElementById("studentRoster");
  teacherElements.groupBoard = document.getElementById("groupBoard");
  teacherElements.scoreboardBody = document.getElementById("scoreboardBody");
  teacherElements.studentAnalysisEmpty = document.getElementById("studentAnalysisEmpty");
  teacherElements.studentAnalysisPanel = document.getElementById("studentAnalysisPanel");
  teacherElements.studentFocusMeta = document.getElementById("studentFocusMeta");
  teacherElements.studentFocusName = document.getElementById("studentFocusName");
  teacherElements.studentFocusBadges = document.getElementById("studentFocusBadges");
  teacherElements.studentFocusSummary = document.getElementById("studentFocusSummary");
  teacherElements.studentRecentAnswers = document.getElementById("studentRecentAnswers");
  teacherElements.studentRadarCanvas = document.getElementById("studentRadarCanvas");
  teacherElements.heatmapPanel = document.getElementById("heatmapPanel");
  teacherElements.historyList = document.getElementById("historyList");
}

function bindTeacherEvents() {
  teacherElements.questionForm.addEventListener("submit", handleQuestionSubmit);
  teacherElements.questionAudienceType.addEventListener("change", updateQuestionAudienceControls);
  teacherElements.newRoomBtn.addEventListener("click", createNewRoom);
  teacherElements.copyRoomBtn.addEventListener("click", () => copyText(teacherState.roomCode));
  teacherElements.copyLinkBtn.addEventListener("click", () => copyText(getJoinLink()));
  teacherElements.closeQuestionBtn.addEventListener("click", closeCurrentQuestion);
  teacherElements.teacherLogoutBtn.addEventListener("click", logoutTeacher);
  teacherElements.questionTargetStudents.addEventListener("click", handleTargetStudentSelection);
  teacherElements.studentRoster.addEventListener("click", handleStudentSelection);
  teacherElements.groupBoard.addEventListener("click", handleStudentSelection);
  teacherElements.groupBoard.addEventListener("dragstart", handleGroupDragStart);
  teacherElements.groupBoard.addEventListener("dragover", handleGroupDragOver);
  teacherElements.groupBoard.addEventListener("drop", handleGroupDrop);
  teacherElements.groupBoard.addEventListener("dragend", handleGroupDragEnd);
  teacherElements.scoreboardBody.addEventListener("click", handleStudentSelection);
  teacherElements.heatmapPanel.addEventListener("click", handleStudentSelection);
  window.addEventListener("resize", handleWindowResize);
}

async function bootTeacherApp() {
  const currentUser = await ensureTeacherSession();
  if (!currentUser) {
    return;
  }

  const savedRoom = (localStorage.getItem(TEACHER_ROOM_KEY) || "").toUpperCase();
  const queryRoom = (new URLSearchParams(window.location.search).get("room") || "").toUpperCase();
  const preferredRoom = queryRoom || savedRoom;

  if (preferredRoom && (await loadTeacherState(preferredRoom))) {
    setTeacherRoom(preferredRoom);
    connectTeacherSocket();
    return;
  }

  await createNewRoom();
}

async function ensureTeacherSession() {
  try {
    const payload = await apiFetch("/api/auth/session");
    if (payload.user.role !== "teacher") {
      window.location.href = payload.user.role === "student" ? "/student" : "/login?role=teacher";
      return null;
    }
    teacherState.currentUser = payload.user;
    teacherElements.teacherAccountName.textContent = payload.user.display_name;
    return payload.user;
  } catch (error) {
    window.location.href = "/login?role=teacher";
    return null;
  }
}

async function createNewRoom() {
  closeTeacherSocket();
  teacherState.selectedStudentId = "";
  teacherState.selectedTargetStudentIds = [];
  teacherState.draggedStudentId = "";
  setTeacherNotice("กำลังสร้างห้องใหม่...", "disconnected");

  try {
    const response = await apiFetch("/api/rooms", {
      method: "POST",
      body: JSON.stringify({ teacher_label: "ครู" }),
    });

    setTeacherRoom(response.room.code);
    await loadTeacherState(response.room.code);
    connectTeacherSocket();
  } catch (error) {
    setTeacherNotice(error.message, "disconnected");
  }
}

async function logoutTeacher() {
  try {
    await apiFetch("/api/auth/logout", { method: "POST" });
  } catch (error) {
    // Ignore logout request errors and still redirect to login.
  }
  closeTeacherSocket(false);
  window.location.href = "/login?role=teacher";
}

async function loadTeacherState(roomCode) {
  try {
    const state = await apiFetch(`/api/rooms/${encodeURIComponent(roomCode)}/state?role=teacher`);
    teacherState.data = state;
    syncQuestionTargetSelection();
    setTeacherRoom(roomCode);
    renderTeacherApp();
    return true;
  } catch (error) {
    teacherState.data = null;
    renderTeacherApp();
    return false;
  }
}

function setTeacherRoom(roomCode) {
  teacherState.roomCode = (roomCode || "").toUpperCase();
  if (teacherState.roomCode) {
    localStorage.setItem(TEACHER_ROOM_KEY, teacherState.roomCode);
  }

  teacherElements.roomCode.textContent = teacherState.roomCode || "-";
  teacherElements.joinLink.href = getJoinLink();
  teacherElements.joinLink.textContent = getJoinLink();
  teacherElements.exportBtn.href = teacherState.roomCode
    ? `/api/rooms/${encodeURIComponent(teacherState.roomCode)}/report.csv`
    : "#";
  updateQuestionAudienceControls();
}

async function handleQuestionSubmit(event) {
  event.preventDefault();

  if (!teacherState.roomCode) {
    setTeacherNotice("ยังไม่มีห้องเรียนสำหรับส่งคำถาม", "disconnected");
    return;
  }

  const rawOptions = [
    teacherElements.optionA.value.trim(),
    teacherElements.optionB.value.trim(),
    teacherElements.optionC.value.trim(),
    teacherElements.optionD.value.trim(),
  ];
  const selectedRawIndex = Number(teacherElements.correctIndex.value);
  const options = [];
  let correctIndex = -1;

  rawOptions.forEach((option, index) => {
    if (!option) {
      return;
    }
    if (index === selectedRawIndex) {
      correctIndex = options.length;
    }
    options.push(option);
  });

  if (!teacherElements.questionPrompt.value.trim()) {
    setTeacherNotice("กรุณากรอกคำถามก่อนส่ง", "disconnected");
    teacherElements.questionPrompt.focus();
    return;
  }

  if (options.length < 2) {
    setTeacherNotice("กรุณากรอกตัวเลือกอย่างน้อย 2 ข้อ", "disconnected");
    return;
  }

  if (correctIndex === -1) {
    setTeacherNotice("คำตอบที่ถูกต้องต้องอ้างอิงตัวเลือกที่มีข้อความ", "disconnected");
    return;
  }

  const tags = parseTagsInput(teacherElements.questionTags.value);
  const scheduledFor = parseScheduledDateTime(teacherElements.questionSchedule.value);
  const audienceType = teacherElements.questionAudienceType.value || "all";
  const targetGroup = audienceType === "group" ? teacherElements.questionTargetGroup.value || null : null;
  const targetStudentIds =
    audienceType === "students" ? [...teacherState.selectedTargetStudentIds] : [];

  if (audienceType === "group" && !targetGroup) {
    setTeacherNotice("กรุณาเลือกกลุ่มเป้าหมายก่อนส่งคำถาม", "disconnected");
    teacherElements.questionTargetGroup.focus();
    return;
  }

  if (audienceType === "students" && !targetStudentIds.length) {
    setTeacherNotice("กรุณาเลือกนักเรียนอย่างน้อย 1 คน", "disconnected");
    return;
  }

  try {
    setTeacherNotice(
      scheduledFor
        ? "กำลังตั้งเวลาส่งคำถาม..."
        : audienceType === "group"
          ? `กำลังส่งคำถามไปยังกลุ่ม ${targetGroup}...`
          : audienceType === "students"
            ? "กำลังส่งคำถามไปยังนักเรียนที่เลือก..."
            : "กำลังส่งคำถามไปยังนักเรียน...",
      "connected"
    );
    const response = await apiFetch(`/api/rooms/${encodeURIComponent(teacherState.roomCode)}/questions`, {
      method: "POST",
      body: JSON.stringify({
        prompt: teacherElements.questionPrompt.value.trim(),
        options,
        correct_index: correctIndex,
        points: Number(teacherElements.questionPoints.value) || 1,
        tags,
        audience_type: audienceType,
        target_group: targetGroup,
        target_student_ids: targetStudentIds,
        scheduled_for: scheduledFor,
      }),
    });

    teacherElements.questionForm.reset();
    teacherElements.correctIndex.value = "0";
    teacherElements.questionPoints.value = "1";
    teacherElements.questionTags.value = "";
    teacherElements.questionSchedule.value = "";
    teacherElements.questionAudienceType.value = "all";
    teacherElements.questionTargetGroup.value = "";
    teacherState.selectedTargetStudentIds = [];
    updateQuestionAudienceControls();
    setTeacherNotice(
      response.question?.status === "scheduled"
        ? "บันทึกคำถามและตั้งเวลาส่งเรียบร้อยแล้ว"
        : "ส่งคำถามเรียบร้อยแล้ว",
      "connected"
    );
  } catch (error) {
    setTeacherNotice(error.message, "disconnected");
  }
}

async function closeCurrentQuestion() {
  const question = teacherState.data?.current_question;
  if (!question || question.status !== "open") {
    return;
  }

  try {
    await apiFetch(
      `/api/rooms/${encodeURIComponent(teacherState.roomCode)}/questions/${question.id}/close`,
      { method: "POST" }
    );
    setTeacherNotice("ปิดคำถามแล้ว", "connected");
  } catch (error) {
    setTeacherNotice(error.message, "disconnected");
  }
}

function handleStudentSelection(event) {
  const trigger = event.target.closest("[data-student-id]");
  if (!trigger) {
    return;
  }

  teacherState.selectedStudentId = trigger.dataset.studentId || "";
  renderTeacherApp();
}

function handleTargetStudentSelection(event) {
  const trigger = event.target.closest("[data-target-student-id]");
  if (!trigger) {
    return;
  }

  const studentId = trigger.dataset.targetStudentId || "";
  if (!studentId) {
    return;
  }

  if (teacherState.selectedTargetStudentIds.includes(studentId)) {
    teacherState.selectedTargetStudentIds = teacherState.selectedTargetStudentIds.filter(
      (item) => item !== studentId
    );
  } else {
    teacherState.selectedTargetStudentIds = [...teacherState.selectedTargetStudentIds, studentId];
  }

  renderTargetStudentList();
}

function syncQuestionTargetSelection() {
  const studentIds = new Set((teacherState.data?.students || []).map((student) => student.id));
  teacherState.selectedTargetStudentIds = teacherState.selectedTargetStudentIds.filter((id) =>
    studentIds.has(id)
  );
}

function updateQuestionAudienceControls() {
  const audienceType = teacherElements.questionAudienceType.value || "all";
  teacherElements.questionTargetGroupField.classList.toggle("is-hidden", audienceType !== "group");
  teacherElements.questionTargetStudentsField.classList.toggle(
    "is-hidden",
    audienceType !== "students"
  );
  renderTargetStudentList();
}

function renderTargetStudentList() {
  const students = teacherState.data?.students || [];
  if (!students.length) {
    teacherElements.questionTargetStudents.className = "target-student-list empty-state";
    teacherElements.questionTargetStudents.textContent = "ยังไม่มีนักเรียนให้เลือก";
    return;
  }

  teacherElements.questionTargetStudents.className = "target-student-list";
  teacherElements.questionTargetStudents.innerHTML = students
    .map((student) => {
      const isSelected = teacherState.selectedTargetStudentIds.includes(student.id);
      return `
        <button
          type="button"
          class="target-student-chip ${isSelected ? "is-selected" : ""}"
          data-target-student-id="${escapeHtml(student.id)}"
        >
          <span>${escapeHtml(student.name)}</span>
          <span class="subtle">${escapeHtml(student.group_label || "-")}</span>
        </button>
      `;
    })
    .join("");
}

function handleGroupDragStart(event) {
  const card = event.target.closest("[data-drag-student-id]");
  if (!card) {
    return;
  }

  teacherState.draggedStudentId = card.dataset.dragStudentId || "";
  if (event.dataTransfer) {
    event.dataTransfer.effectAllowed = "move";
    event.dataTransfer.setData("text/plain", teacherState.draggedStudentId);
  }
}

function handleGroupDragOver(event) {
  if (!event.target.closest("[data-group-label]")) {
    return;
  }
  event.preventDefault();
  if (event.dataTransfer) {
    event.dataTransfer.dropEffect = "move";
  }
}

async function handleGroupDrop(event) {
  const groupColumn = event.target.closest("[data-group-label]");
  if (!groupColumn) {
    return;
  }

  event.preventDefault();
  const studentId =
    teacherState.draggedStudentId ||
    (event.dataTransfer ? event.dataTransfer.getData("text/plain") : "");
  const groupLabel = groupColumn.dataset.groupLabel || "";
  teacherState.draggedStudentId = "";
  if (!studentId) {
    return;
  }

  const currentStudent = (teacherState.data?.students || []).find((student) => student.id === studentId);
  if (!currentStudent) {
    return;
  }

  const normalizedCurrentGroup = currentStudent.group_label || "";
  if (normalizedCurrentGroup === groupLabel) {
    return;
  }

  try {
    setTeacherNotice(
      groupLabel ? `กำลังย้าย ${currentStudent.name} ไปกลุ่ม ${groupLabel}...` : `กำลังนำ ${currentStudent.name} ออกจากกลุ่ม...`,
      "connected"
    );
    await apiFetch(
      `/api/rooms/${encodeURIComponent(teacherState.roomCode)}/students/${encodeURIComponent(studentId)}/group`,
      {
        method: "POST",
        body: JSON.stringify({ group_label: groupLabel || null }),
      }
    );
    setTeacherNotice(
      groupLabel ? `ย้าย ${currentStudent.name} ไปกลุ่ม ${groupLabel} แล้ว` : `ล้างกลุ่มของ ${currentStudent.name} แล้ว`,
      "connected"
    );
  } catch (error) {
    setTeacherNotice(error.message, "disconnected");
  }
}

function handleGroupDragEnd() {
  teacherState.draggedStudentId = "";
}

function handleWindowResize() {
  window.clearTimeout(teacherState.resizeTimer);
  teacherState.resizeTimer = window.setTimeout(() => {
    if (!teacherElements.studentAnalysisPanel.classList.contains("is-hidden")) {
      drawSelectedStudentRadar();
    }
  }, 120);
}

function connectTeacherSocket() {
  if (!teacherState.roomCode) {
    return;
  }

  closeTeacherSocket();
  const wsUrl = buildWebSocketUrl(`/ws/${encodeURIComponent(teacherState.roomCode)}?role=teacher`);
  const socket = new WebSocket(wsUrl);
  teacherState.socket = socket;

  socket.addEventListener("open", () => {
    setTeacherNotice("เชื่อมต่อสดแล้ว", "connected");
    clearTimeout(teacherState.reconnectTimer);
    teacherState.heartbeatTimer = window.setInterval(() => {
      if (socket.readyState === WebSocket.OPEN) {
        socket.send("ping");
      }
    }, 15000);
  });

  socket.addEventListener("message", (event) => {
    const payload = JSON.parse(event.data);
    if (payload.type === "room_state") {
      teacherState.data = payload.payload;
      syncQuestionTargetSelection();
      renderTeacherApp();
    }
  });

  socket.addEventListener("close", () => {
    if (socket.codexManualClose) {
      return;
    }
    window.clearInterval(teacherState.heartbeatTimer);
    teacherState.heartbeatTimer = null;
    setTeacherNotice("การเชื่อมต่อหลุด กำลังเชื่อมต่อใหม่...", "disconnected");
    teacherState.reconnectTimer = window.setTimeout(connectTeacherSocket, 1800);
  });
}

function closeTeacherSocket(keepRoom = true) {
  if (teacherState.socket) {
    teacherState.socket.codexManualClose = true;
    teacherState.socket.close();
    teacherState.socket = null;
  }
  window.clearInterval(teacherState.heartbeatTimer);
  window.clearTimeout(teacherState.reconnectTimer);
  teacherState.heartbeatTimer = null;
  teacherState.reconnectTimer = null;

  if (!keepRoom) {
    teacherState.roomCode = "";
    teacherState.selectedStudentId = "";
    teacherState.selectedTargetStudentIds = [];
    localStorage.removeItem(TEACHER_ROOM_KEY);
  }
}

function renderTeacherApp() {
  syncSelectedStudent();
  updateQuestionAudienceControls();
  renderAnalytics();
  renderRoster();
  renderGroupBoard();
  renderScoreboard();
  renderHeatmap();
  renderCurrentQuestion();
  renderStudentAnalysis();
  renderHistory();
}

function syncSelectedStudent() {
  const students = teacherState.data?.students || [];
  if (!students.length) {
    teacherState.selectedStudentId = "";
    teacherState.selectedTargetStudentIds = [];
    return;
  }

  syncQuestionTargetSelection();
  if (!students.some((student) => student.id === teacherState.selectedStudentId)) {
    teacherState.selectedStudentId = students[0].id;
  }
}

function renderAnalytics() {
  const analytics = teacherState.data?.analytics;
  if (!analytics) {
    teacherElements.analyticsGrid.innerHTML = `<div class="empty-state">ยังไม่มีข้อมูลห้องเรียน</div>`;
    return;
  }

  const cards = [
    ["Linked Accounts", analytics.linked_student_accounts ?? analytics.total_students],
    ["นักเรียนทั้งหมด", analytics.total_students],
    ["ออนไลน์ตอนนี้", analytics.online_students],
    ["จำนวนคำถาม", analytics.total_questions],
    ["คำตอบที่ส่ง", analytics.total_answers],
    ["ความแม่นยำเฉลี่ย", `${analytics.accuracy_rate}%`],
    ["คะแนนสูงสุด", analytics.highest_score],
  ];

  teacherElements.analyticsGrid.innerHTML = cards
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

function renderRoster() {
  const students = teacherState.data?.students || [];

  if (!students.length) {
    teacherElements.studentRoster.innerHTML = `ยังไม่มีนักเรียนเข้าห้อง`;
    return;
  }

  teacherElements.studentRoster.innerHTML = students
    .map(
      (student) => `
        <article
          class="roster-item ${teacherState.selectedStudentId === student.id ? "is-active" : ""}"
          data-student-id="${escapeHtml(student.id)}"
        >
          <div class="analysis-click-target">
            <strong>${escapeHtml(student.name)}</strong>
            <div class="roster-meta">
              <span>กลุ่ม ${escapeHtml(student.group_label || "-")}</span>
              <span>ตอบแล้ว ${student.answered_count} ข้อ</span>
              <span>ถูก ${student.correct_count} ข้อ</span>
              <span>คะแนน ${student.total_score}</span>
              <span>มีส่วนร่วม ${student.participation_rate ?? 0}%</span>
            </div>
          </div>
          <span class="status-dot ${student.online ? "online" : "offline"}">
            ${student.online ? "ออนไลน์" : "ออฟไลน์"}
          </span>
        </article>
      `
    )
    .join("");
}

function renderGroupBoard() {
  const students = teacherState.data?.students || [];
  if (!students.length) {
    teacherElements.groupBoard.className = "group-board empty-state";
    teacherElements.groupBoard.textContent = "ยังไม่มีนักเรียนเข้าห้อง";
    return;
  }

  const groupColumns = [
    { label: "ยังไม่จัดกลุ่ม", value: "" },
    ..."ABCDEFG".split("").map((groupLabel) => ({
      label: `Group ${groupLabel}`,
      value: groupLabel,
    })),
  ];

  teacherElements.groupBoard.className = "group-board";
  teacherElements.groupBoard.innerHTML = groupColumns
    .map((group) => {
      const members = students.filter((student) => (student.group_label || "") === group.value);
      const memberCards = members.length
        ? members
            .map(
              (student) => `
                <article
                  class="group-student-card ${
                    teacherState.selectedStudentId === student.id ? "is-active" : ""
                  } ${teacherState.selectedTargetStudentIds.includes(student.id) ? "is-targeted" : ""}"
                  draggable="true"
                  data-drag-student-id="${escapeHtml(student.id)}"
                  data-student-id="${escapeHtml(student.id)}"
                >
                  <div>
                    <strong>${escapeHtml(student.name)}</strong>
                    <div class="group-student-meta">
                      <span>คะแนน ${student.total_score}</span>
                      <span>ตอบ ${student.answered_count} ข้อ</span>
                    </div>
                  </div>
                  <span class="status-dot ${student.online ? "online" : "offline"}">
                    ${student.online ? "ออนไลน์" : "ออฟไลน์"}
                  </span>
                </article>
              `
            )
            .join("")
        : `<div class="group-drop-hint">ลากนักเรียนมาวางที่นี่</div>`;

      return `
        <section class="group-column" data-group-label="${escapeHtml(group.value)}">
          <div class="group-column-head">
            <strong>${escapeHtml(group.label)}</strong>
            <span>${members.length} คน</span>
          </div>
          <div class="group-column-body" data-group-label="${escapeHtml(group.value)}">
            ${memberCards}
          </div>
        </section>
      `;
    })
    .join("");
}

function renderScoreboard() {
  const students = teacherState.data?.students || [];

  if (!students.length) {
    teacherElements.scoreboardBody.innerHTML = `
      <tr>
        <td colspan="8" class="table-empty">ยังไม่มีข้อมูลคะแนน</td>
      </tr>
    `;
    return;
  }

  teacherElements.scoreboardBody.innerHTML = students
    .map(
      (student) => `
        <tr
          class="score-row ${teacherState.selectedStudentId === student.id ? "is-active" : ""}"
          data-student-id="${escapeHtml(student.id)}"
        >
          <td>${student.rank}</td>
          <td>${escapeHtml(student.name)}</td>
          <td>${escapeHtml(student.group_label || "-")}</td>
          <td>${student.online ? "ออนไลน์" : "ออฟไลน์"}</td>
          <td>${student.total_score}</td>
          <td>${student.correct_count}</td>
          <td>${student.wrong_count}</td>
          <td>${student.accuracy}%</td>
        </tr>
      `
    )
    .join("");
}

function renderHeatmap() {
  const heatmap = teacherState.data?.heatmap;

  if (!heatmap?.questions?.length || !heatmap?.rows?.length) {
    teacherElements.heatmapPanel.className = "empty-state";
    teacherElements.heatmapPanel.textContent = "เมื่อมีคำถามและคำตอบแล้ว heat map จะปรากฏที่นี่";
    return;
  }

  const questionHeaders = heatmap.questions
    .map(
      (question) => `
        <th title="${escapeHtml(`${question.prompt} | ${question.audience_label}`)}">
          <div class="heatmap-question-head">
            <strong>${escapeHtml(question.label)}</strong>
            <span>${question.accuracy}%</span>
          </div>
        </th>
      `
    )
    .join("");

  const rows = heatmap.rows
    .map((row) => {
      const cells = row.cells
        .map((cell) => {
          const meta = getHeatmapStatusMeta(cell.status);
          const tooltip = buildHeatmapTooltip(row.student_name, cell);
          const intensity =
            cell.status === "not_targeted" ? 0 : Math.max(0.1, Number(cell.value || 0) / 100);
          return `
            <td title="${escapeHtml(tooltip)}">
              <div
                class="heatmap-cell ${meta.className}"
                style="--heat-intensity: ${intensity}"
              >
                ${escapeHtml(meta.shortLabel)}
              </div>
            </td>
          `;
        })
        .join("");

      return `
        <tr class="${teacherState.selectedStudentId === row.student_id ? "heatmap-row-active" : ""}">
          <td class="heatmap-student-cell" data-student-id="${escapeHtml(row.student_id)}">
            <div>
              <strong>${escapeHtml(row.student_name)}</strong>
              <div class="subtle">
                กลุ่ม ${escapeHtml(row.group_label || "-")} • คะแนน ${row.total_score} • แม่นยำ ${row.accuracy}%
              </div>
            </div>
          </td>
          ${cells}
        </tr>
      `;
    })
    .join("");

  teacherElements.heatmapPanel.className = "heatmap-shell";
  teacherElements.heatmapPanel.innerHTML = `
    <div class="heatmap-legend">
      <span class="heatmap-legend-item"><span class="heatmap-swatch correct"></span> ตอบถูก</span>
      <span class="heatmap-legend-item"><span class="heatmap-swatch wrong"></span> ตอบผิด</span>
      <span class="heatmap-legend-item"><span class="heatmap-swatch pending"></span> ยังไม่ตอบ</span>
      <span class="heatmap-legend-item"><span class="heatmap-swatch missed"></span> ข้ามข้อ</span>
      <span class="heatmap-legend-item"><span class="heatmap-swatch not-targeted"></span> ไม่ได้เป็นผู้รับ</span>
    </div>
    <div class="table-wrap heatmap-wrap">
      <table class="data-table heatmap-table">
        <thead>
          <tr>
            <th>นักเรียน</th>
            ${questionHeaders}
          </tr>
        </thead>
        <tbody>${rows}</tbody>
      </table>
    </div>
  `;
}

function renderCurrentQuestion() {
  const question = teacherState.data?.current_question;
  teacherElements.closeQuestionBtn.disabled = !question || question.status !== "open";

  if (!question) {
    teacherElements.currentQuestionPanel.className = "empty-state";
    teacherElements.currentQuestionPanel.textContent = "ยังไม่มีคำถามในห้องนี้";
    return;
  }

  const statusMeta = getQuestionStatusMeta(question.status);
  const summaryParts = [
    `<span class="answer-chip">${statusMeta.label}</span>`,
    `<span class="answer-chip">คะแนน ${question.points}</span>`,
    `<span class="answer-chip">${escapeHtml(question.audience_label || "ทั้งห้อง")}</span>`,
  ];
  if (question.status === "scheduled") {
    summaryParts.push(`<span class="answer-chip pending">คำถามนี้จะเปิดอัตโนมัติเมื่อถึงเวลา</span>`);
  } else {
    summaryParts.push(`<span class="answer-chip">ตอบแล้ว ${question.answer_count}</span>`);
    summaryParts.push(`<span class="answer-chip pending">รออีก ${question.pending_count}</span>`);
  }
  if (question.scheduled_for) {
    summaryParts.push(
      `<span class="answer-chip pending">ตั้งเวลา ${escapeHtml(formatDateTime(question.scheduled_for))}</span>`
    );
  }
  summaryParts.push(`<span class="answer-chip pending">ผู้รับ ${question.recipient_count || 0} คน</span>`);
  const summary = summaryParts.join("");
  const tagMarkup = renderTagChips(question.tags || []);
  const captionParts = [`สร้างเมื่อ ${formatDateTime(question.created_at)}`];
  if (question.activated_at && question.activated_at !== question.created_at) {
    captionParts.push(`เริ่มรับคำตอบ ${formatDateTime(question.activated_at)}`);
  }
  if (question.scheduled_for && question.status === "scheduled") {
    captionParts.push(`รอส่งตามเวลา ${formatDateTime(question.scheduled_for)}`);
  }
  const caption = captionParts.join(" • ");

  const optionBars = question.options
    .map(
      (option) => `
        <article class="option-bar ${option.is_correct ? "correct-option" : ""}">
          <div class="option-bar-head">
            <div>
              <span class="option-letter">${escapeHtml(option.label)}</span>
              <strong>${escapeHtml(option.text)}</strong>
            </div>
            <div class="subtle">
              ${option.answer_count} คน (${option.answer_percent}%)
            </div>
          </div>
          <div class="bar-track">
            <div class="bar-fill" style="width: ${option.answer_percent}%"></div>
          </div>
        </article>
      `
    )
    .join("");

  const responses = question.status === "scheduled"
    ? `<div class="empty-state">คำถามนี้ยังไม่ถูกปล่อย ระบบจะส่งให้นักเรียนอัตโนมัติเมื่อถึงเวลาที่ตั้งไว้</div>`
    : question.responses.length
    ? question.responses
        .map((response) => {
          if (!response.answered_at) {
            return `
              <article class="response-item">
                <div>
                  <strong>${escapeHtml(response.student_name)}</strong>
                  <div class="subtle">กลุ่ม ${escapeHtml(response.student_group || "-")} • ยังไม่ได้ตอบ</div>
                </div>
                <span class="status-badge waiting">รอตอบ</span>
              </article>
            `;
          }

          return `
              <article class="response-item">
                <div>
                  <strong>${escapeHtml(response.student_name)}</strong>
                  <div class="subtle">
                    กลุ่ม ${escapeHtml(response.student_group || "-")} • เลือก ${escapeHtml(
                      response.option_label
                    )}. ${escapeHtml(response.option_text)}
                  </div>
                </div>
                <span class="status-badge ${response.is_correct ? "correct" : "wrong"}">
                ${response.is_correct ? "ถูก" : "ผิด"}
              </span>
            </article>
          `;
        })
        .join("")
    : `<div class="empty-state">ยังไม่มีคำตอบจากนักเรียน</div>`;

  teacherElements.currentQuestionPanel.className = "question-panel";
  teacherElements.currentQuestionPanel.innerHTML = `
    <div class="question-head">
      <div>
        <p class="question-caption">${escapeHtml(caption)}</p>
        <h3 class="question-title">${escapeHtml(question.prompt)}</h3>
        ${tagMarkup}
      </div>
      <div class="question-summary">${summary}</div>
    </div>
    <section>
      <h3>การกระจายคำตอบ</h3>
      <div class="option-bars">${optionBars}</div>
    </section>
    <section>
      <h3>รายชื่อนักเรียนและผลตอบ</h3>
      <div class="response-list">${responses}</div>
    </section>
  `;
}

function renderStudentAnalysis() {
  const students = teacherState.data?.students || [];
  const analytics = teacherState.data?.student_analytics || {};

  if (!students.length || !teacherState.selectedStudentId) {
    teacherElements.studentAnalysisEmpty.classList.remove("is-hidden");
    teacherElements.studentAnalysisPanel.classList.add("is-hidden");
    return;
  }

  const detail = analytics[teacherState.selectedStudentId];
  if (!detail) {
    teacherElements.studentAnalysisEmpty.classList.remove("is-hidden");
    teacherElements.studentAnalysisPanel.classList.add("is-hidden");
    return;
  }

  const summary = detail.summary;
  const totalQuestions = teacherState.data?.analytics?.total_questions || 0;

  teacherElements.studentAnalysisEmpty.classList.add("is-hidden");
  teacherElements.studentAnalysisPanel.classList.remove("is-hidden");
  teacherElements.studentFocusMeta.textContent = `อันดับ ${summary.rank} ของห้อง • ${
    summary.online ? "ออนไลน์ตอนนี้" : "ยังไม่ออนไลน์"
  } • กลุ่ม ${summary.group_label || "-"} • ตอบ ${summary.answered_count}/${
    summary.targeted_question_count || totalQuestions
  } ข้อ`;
  teacherElements.studentFocusName.textContent = detail.student_name;
  teacherElements.studentFocusBadges.innerHTML = `
    <span class="answer-chip">จุดเด่น ${escapeHtml(detail.top_strength?.label || "-")}</span>
    <span class="answer-chip pending">ควรเสริม ${escapeHtml(detail.focus_area?.label || "-")}</span>
  `;

  const summaryCards = [
    ["คะแนนรวม", summary.total_score],
    ["ความแม่นยำ", `${summary.accuracy}%`],
    ["การมีส่วนร่วม", `${summary.participation_rate}%`],
    ["ผลสัมฤทธิ์", `${summary.score_rate}%`],
    ["ตอบเฉลี่ย", formatResponseSeconds(summary.avg_response_seconds)],
    ["ความเร็วเทียบห้อง", `${summary.speed_score}%`],
  ];

  teacherElements.studentFocusSummary.innerHTML = summaryCards
    .map(
      ([label, value]) => `
        <article class="metric-card compact-metric-card">
          <span class="metric-label">${escapeHtml(label)}</span>
          <strong class="metric-value">${escapeHtml(String(value))}</strong>
        </article>
      `
    )
    .join("");

  if (!detail.recent_results.length) {
    teacherElements.studentRecentAnswers.innerHTML = `<div class="empty-state">ยังไม่มีคำตอบย้อนหลัง</div>`;
  } else {
    teacherElements.studentRecentAnswers.innerHTML = detail.recent_results
      .map((result) => {
        const statusMeta = getRecentStatusMeta(result.status);
        const description = result.selected_option_label
          ? `เลือก ${result.selected_option_label}. ${result.selected_option_text}`
          : result.status === "pending"
            ? "คำถามนี้ยังเปิดอยู่และนักเรียนยังไม่ตอบ"
            : "นักเรียนไม่ได้ส่งคำตอบในข้อนี้";
        const speedText =
          result.response_seconds === null
            ? ""
            : `<span>ใช้เวลา ${formatResponseSeconds(result.response_seconds)}</span>`;

        return `
          <article class="history-item history-item-vertical">
            <div>
              <strong>${escapeHtml(result.question_prompt)}</strong>
              <div class="history-meta">
                <span>คะแนน ${result.points}</span>
                <span>${escapeHtml(result.audience_label || "ทั้งห้อง")}</span>
                <span>${escapeHtml(description)}</span>
                ${speedText}
              </div>
            </div>
            <span class="status-badge ${statusMeta.className}">
              ${escapeHtml(statusMeta.label)}
            </span>
          </article>
        `;
      })
      .join("");
  }

  drawSelectedStudentRadar();
}

function drawSelectedStudentRadar() {
  const detail = teacherState.data?.student_analytics?.[teacherState.selectedStudentId];
  if (!detail) {
    return;
  }

  drawRadarChart(teacherElements.studentRadarCanvas, detail.radar_metrics);
}

function drawRadarChart(canvas, metrics) {
  if (!canvas || !metrics?.length) {
    return;
  }

  const parent = canvas.parentElement;
  const size = Math.max(280, Math.min(parent.clientWidth || 360, 420));
  const dpr = window.devicePixelRatio || 1;
  const context = canvas.getContext("2d");
  canvas.width = Math.floor(size * dpr);
  canvas.height = Math.floor(size * dpr);
  canvas.style.width = `${size}px`;
  canvas.style.height = `${size}px`;

  context.setTransform(dpr, 0, 0, dpr, 0, 0);
  context.clearRect(0, 0, size, size);

  const centerX = size / 2;
  const centerY = size / 2;
  const radius = size * 0.3;
  const levels = 5;
  const points = metrics.map((metric, index) => {
    const angle = (-Math.PI / 2) + ((Math.PI * 2) / metrics.length) * index;
    return {
      metric,
      angle,
      x: centerX + Math.cos(angle) * radius * (metric.value / 100),
      y: centerY + Math.sin(angle) * radius * (metric.value / 100),
      axisX: centerX + Math.cos(angle) * radius,
      axisY: centerY + Math.sin(angle) * radius,
    };
  });

  context.lineWidth = 1;
  context.strokeStyle = "rgba(22, 58, 153, 0.15)";
  for (let level = 1; level <= levels; level += 1) {
    const levelRadius = radius * (level / levels);
    context.beginPath();
    points.forEach((point, index) => {
      const x = centerX + Math.cos(point.angle) * levelRadius;
      const y = centerY + Math.sin(point.angle) * levelRadius;
      if (index === 0) {
        context.moveTo(x, y);
      } else {
        context.lineTo(x, y);
      }
    });
    context.closePath();
    context.stroke();
  }

  points.forEach((point) => {
    context.beginPath();
    context.moveTo(centerX, centerY);
    context.lineTo(point.axisX, point.axisY);
    context.stroke();
  });

  context.beginPath();
  points.forEach((point, index) => {
    if (index === 0) {
      context.moveTo(point.x, point.y);
    } else {
      context.lineTo(point.x, point.y);
    }
  });
  context.closePath();
  context.fillStyle = "rgba(31, 79, 209, 0.22)";
  context.strokeStyle = "rgba(31, 79, 209, 0.95)";
  context.lineWidth = 2;
  context.fill();
  context.stroke();

  points.forEach((point) => {
    context.beginPath();
    context.arc(point.x, point.y, 4, 0, Math.PI * 2);
    context.fillStyle = "#1f4fd1";
    context.fill();
  });

  context.fillStyle = "#1d2433";
  context.font = '700 13px "Leelawadee UI", "Noto Sans Thai", sans-serif';
  points.forEach((point) => {
    const labelDistance = radius + 22;
    const labelX = centerX + Math.cos(point.angle) * labelDistance;
    const labelY = centerY + Math.sin(point.angle) * labelDistance;
    const align =
      labelX < centerX - 12 ? "right" : labelX > centerX + 12 ? "left" : "center";

    context.textAlign = align;
    context.textBaseline = labelY > centerY + 16 ? "top" : labelY < centerY - 16 ? "bottom" : "middle";
    context.fillText(point.metric.label, labelX, labelY);

    context.font = '600 12px "Leelawadee UI", "Noto Sans Thai", sans-serif';
    context.fillStyle = "#5c6475";
    const valueY =
      context.textBaseline === "top"
        ? labelY + 18
        : context.textBaseline === "bottom"
          ? labelY - 18
          : labelY + 16;
    context.fillText(`${Math.round(point.metric.value)}%`, labelX, valueY);
    context.font = '700 13px "Leelawadee UI", "Noto Sans Thai", sans-serif';
    context.fillStyle = "#1d2433";
  });
}

function renderHistory() {
  const history = teacherState.data?.question_history || [];

  if (!history.length) {
    teacherElements.historyList.innerHTML = "เมื่อส่งคำถามแล้ว ประวัติจะปรากฏที่นี่";
    return;
  }

  teacherElements.historyList.innerHTML = history
    .map(
      (item) => `
        <article class="history-item">
          <div>
            <strong>${escapeHtml(item.prompt)}</strong>
            ${renderTagChips(item.tags || [])}
            <div class="history-meta">
              <span>${escapeHtml(getQuestionStatusMeta(item.status).label)}</span>
              <span>คะแนน ${item.points}</span>
              <span>${escapeHtml(item.audience_label || "ทั้งห้อง")}</span>
              <span>ถูก ${item.correct_count}/${item.answer_count}</span>
              <span>แม่นยำ ${item.accuracy}%</span>
              ${item.scheduled_for ? `<span>ตั้งเวลา ${escapeHtml(formatDateTime(item.scheduled_for))}</span>` : ""}
              ${
                item.activated_at && item.activated_at !== item.created_at
                  ? `<span>เริ่มจริง ${escapeHtml(formatDateTime(item.activated_at))}</span>`
                  : ""
              }
            </div>
          </div>
          <div class="subtle">
            เฉลย ${escapeHtml(item.correct_option_label || "-")}. ${escapeHtml(
              item.correct_option_text || "-"
            )}
          </div>
        </article>
      `
    )
    .join("");
}

function parseTagsInput(rawValue) {
  return String(rawValue || "")
    .split(",")
    .map((tag) => tag.trim())
    .filter(Boolean)
    .slice(0, 6);
}

function parseScheduledDateTime(rawValue) {
  if (!rawValue) {
    return null;
  }

  const parsed = new Date(rawValue);
  if (Number.isNaN(parsed.getTime())) {
    return null;
  }

  return parsed.toISOString();
}

function renderTagChips(tags) {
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

function getQuestionStatusMeta(status) {
  if (status === "open") {
    return { label: "กำลังเปิดรับคำตอบ" };
  }
  if (status === "scheduled") {
    return { label: "ตั้งเวลาส่งไว้แล้ว" };
  }
  return { label: "ปิดคำถามแล้ว" };
}

function getHeatmapStatusMeta(status) {
  if (status === "correct") {
    return { shortLabel: "C", className: "correct" };
  }
  if (status === "wrong") {
    return { shortLabel: "W", className: "wrong" };
  }
  if (status === "pending") {
    return { shortLabel: "P", className: "pending" };
  }
  if (status === "not_targeted") {
    return { shortLabel: "·", className: "not-targeted" };
  }
  return { shortLabel: "-", className: "missed" };
}

function buildHeatmapTooltip(studentName, cell) {
  const parts = [studentName];

  if (cell.status === "correct") {
    parts.push("ตอบถูก");
  } else if (cell.status === "wrong") {
    parts.push("ตอบผิด");
  } else if (cell.status === "pending") {
    parts.push("ยังไม่ตอบ");
  } else if (cell.status === "not_targeted") {
    parts.push("คำถามข้อนี้ไม่ได้ส่งถึงนักเรียนคนนี้");
    return parts.join(" | ");
  } else {
    parts.push("ไม่ได้ส่งคำตอบ");
  }

  if (cell.selected_option_label) {
    parts.push(`เลือก ${cell.selected_option_label}. ${cell.selected_option_text}`);
  }

  if (cell.correct_option_label) {
    parts.push(`เฉลย ${cell.correct_option_label}. ${cell.correct_option_text}`);
  }

  if (cell.response_seconds !== null && cell.response_seconds !== undefined) {
    parts.push(`ใช้เวลา ${formatResponseSeconds(cell.response_seconds)}`);
  }

  return parts.join(" | ");
}

function getRecentStatusMeta(status) {
  if (status === "correct") {
    return { label: "ตอบถูก", className: "correct" };
  }
  if (status === "wrong") {
    return { label: "ตอบผิด", className: "wrong" };
  }
  if (status === "pending") {
    return { label: "ยังไม่ตอบ", className: "waiting" };
  }
  return { label: "ขาดคำตอบ", className: "neutral" };
}

function formatResponseSeconds(value) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) {
    return "-";
  }
  return `${Number(value).toFixed(1)} วิ`;
}

function setTeacherNotice(message, status = "connected") {
  teacherElements.teacherNotice.textContent = message;
  teacherElements.teacherNotice.className = `status-pill ${
    status === "connected" ? "connected" : "disconnected"
  }`;
}

function getJoinLink() {
  if (!teacherState.roomCode) {
    return "#";
  }
  return `${window.location.origin}/student?room=${encodeURIComponent(teacherState.roomCode)}`;
}

async function copyText(value) {
  if (!value || value === "#") {
    return;
  }

  try {
    await navigator.clipboard.writeText(value);
    setTeacherNotice("คัดลอกเรียบร้อยแล้ว", "connected");
  } catch (error) {
    setTeacherNotice("คัดลอกไม่สำเร็จ กรุณาคัดลอกเองจากหน้าจอ", "disconnected");
  }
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
      window.location.href = "/login?role=teacher";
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
