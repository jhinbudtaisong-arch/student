from __future__ import annotations

import asyncio
import contextlib
import re
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.database import Database
from app.security import hash_password, verify_password


BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"
DB_PATH = BASE_DIR / "classroom.db"
SESSION_COOKIE_NAME = "korpor_session"
SESSION_MAX_AGE = 60 * 60 * 24 * 14
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9._-]{3,50}$")


class RoomCreateRequest(BaseModel):
    teacher_label: str = "ครู"


class StudentJoinRequest(BaseModel):
    name: str | None = Field(default=None, max_length=100)


class QuestionCreateRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=500)
    options: list[str] = Field(min_length=2, max_length=6)
    correct_index: int
    points: int = Field(default=1, gt=0, le=100)
    tags: list[str] = Field(default_factory=list, max_length=6)
    audience_type: str = Field(default="all", max_length=32)
    target_group: str | None = Field(default=None, max_length=1)
    target_student_ids: list[str] = Field(default_factory=list, max_length=200)
    scheduled_for: str | None = Field(default=None, max_length=64)
    time_limit_seconds: int | None = Field(default=None, ge=5, le=3600)


class AnswerCreateRequest(BaseModel):
    student_id: str | None = Field(default=None, min_length=1)
    option_id: str = Field(min_length=1)


class StudentGroupUpdateRequest(BaseModel):
    group_label: str | None = Field(default=None, max_length=1)


class AuthRegisterRequest(BaseModel):
    role: str
    username: str = Field(min_length=3, max_length=50)
    password: str = Field(min_length=6, max_length=128)
    display_name: str = Field(min_length=1, max_length=100)


class AuthLoginRequest(BaseModel):
    role: str
    username: str = Field(min_length=3, max_length=50)
    password: str = Field(min_length=6, max_length=128)


class ConnectionManager:
    def __init__(self, database: Database) -> None:
        self.database = database
        self.teacher_sockets: dict[str, set[WebSocket]] = {}
        self.student_sockets: dict[str, dict[str, set[WebSocket]]] = {}

    async def register_teacher(self, room_code: str, websocket: WebSocket) -> None:
        await websocket.accept()
        self.teacher_sockets.setdefault(room_code, set()).add(websocket)

    async def register_student(
        self,
        room_code: str,
        student_id: str,
        websocket: WebSocket,
    ) -> None:
        await websocket.accept()
        room_students = self.student_sockets.setdefault(room_code, {})
        room_students.setdefault(student_id, set()).add(websocket)

    def disconnect_teacher(self, room_code: str, websocket: WebSocket) -> None:
        room_teachers = self.teacher_sockets.get(room_code)
        if not room_teachers:
            return
        room_teachers.discard(websocket)
        if not room_teachers:
            self.teacher_sockets.pop(room_code, None)

    def disconnect_student(self, room_code: str, student_id: str, websocket: WebSocket) -> None:
        room_students = self.student_sockets.get(room_code)
        if not room_students:
            return
        sockets = room_students.get(student_id)
        if not sockets:
            return
        sockets.discard(websocket)
        if not sockets:
            room_students.pop(student_id, None)
        if not room_students:
            self.student_sockets.pop(room_code, None)

    def online_student_ids(self, room_code: str) -> list[str]:
        return list(self.student_sockets.get(room_code, {}).keys())

    async def push_room_state(self, room_code: str) -> None:
        normalized = room_code.strip().upper()

        if normalized in self.teacher_sockets:
            try:
                teacher_payload = {
                    "type": "room_state",
                    "payload": self.database.get_teacher_state(
                        normalized,
                        online_student_ids=self.online_student_ids(normalized),
                    ),
                }
            except KeyError:
                teacher_payload = None

            if teacher_payload:
                for websocket in list(self.teacher_sockets.get(normalized, set())):
                    if not await self._safe_send(websocket, teacher_payload):
                        self.disconnect_teacher(normalized, websocket)

        room_students = self.student_sockets.get(normalized, {})
        for student_id, sockets in list(room_students.items()):
            try:
                payload = {
                    "type": "room_state",
                    "payload": self.database.get_student_state(normalized, student_id),
                }
            except KeyError:
                payload = {"type": "error", "message": "student_not_found"}

            for websocket in list(sockets):
                if not await self._safe_send(websocket, payload):
                    self.disconnect_student(normalized, student_id, websocket)

    async def _safe_send(self, websocket: WebSocket, payload: dict) -> bool:
        try:
            await websocket.send_json(payload)
            return True
        except Exception:
            return False


database = Database(DB_PATH)
manager = ConnectionManager(database)
ERROR_MESSAGES = {
    "room_not_found": "ไม่พบห้องเรียนนี้",
    "student_not_found": "ไม่พบนักเรียนในห้องนี้",
    "question_not_found": "ไม่พบคำถามข้อนี้",
    "forbidden_room_access": "คุณไม่มีสิทธิ์เข้าถึงห้องเรียนนี้",
    "forbidden_student_access": "คุณไม่มีสิทธิ์เข้าถึงข้อมูลนักเรียนนี้",
}

app = FastAPI(title="Korpor Classroom", version="1.2.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


async def _scheduled_question_dispatcher() -> None:
    while True:
        try:
            room_codes = database.activate_due_scheduled_questions()
            for room_code in room_codes:
                await manager.push_room_state(room_code)
        except Exception:
            # Keep the scheduler alive even if one dispatch cycle fails.
            pass
        await asyncio.sleep(1)


@app.on_event("startup")
async def startup_scheduler() -> None:
    app.state.scheduler_task = asyncio.create_task(_scheduled_question_dispatcher())


@app.on_event("shutdown")
async def shutdown_scheduler() -> None:
    scheduler_task = getattr(app.state, "scheduler_task", None)
    if scheduler_task:
        scheduler_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await scheduler_task


def _bad_request(message: str) -> HTTPException:
    return HTTPException(status_code=400, detail=message)


def _unauthorized(message: str = "กรุณาเข้าสู่ระบบก่อน") -> HTTPException:
    return HTTPException(status_code=401, detail=message)


def _forbidden(message: str = "คุณไม่มีสิทธิ์เข้าถึงข้อมูลนี้") -> HTTPException:
    return HTTPException(status_code=403, detail=message)


def _not_found(message: str) -> HTTPException:
    return HTTPException(status_code=404, detail=message)


def _lookup_key_error(exc: KeyError) -> str:
    raw = exc.args[0] if exc.args else "not_found"
    return ERROR_MESSAGES.get(str(raw), "ไม่พบข้อมูลที่ต้องการ")


def _lookup_permission_error(exc: PermissionError) -> str:
    raw = exc.args[0] if exc.args else "forbidden"
    return ERROR_MESSAGES.get(str(raw), "คุณไม่มีสิทธิ์เข้าถึงข้อมูลนี้")


def _public_user(user: dict) -> dict:
    return {
        "id": user["id"],
        "username": user["username"],
        "role": user["role"],
        "display_name": user["display_name"],
        "approval_status": user.get("approval_status", "approved"),
    }


def _set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=SESSION_MAX_AGE,
        httponly=True,
        samesite="lax",
    )


def _clear_session_cookie(response: Response) -> None:
    response.delete_cookie(key=SESSION_COOKIE_NAME, samesite="lax")


def _current_user_from_request(request: Request) -> dict | None:
    token = request.cookies.get(SESSION_COOKIE_NAME)
    return database.get_user_by_session(token)


def _current_user_from_websocket(websocket: WebSocket) -> dict | None:
    token = websocket.cookies.get(SESSION_COOKIE_NAME)
    return database.get_user_by_session(token)


def _ensure_user_approved(user: dict) -> None:
    if user["role"] == "admin":
        return

    approval_status = (user.get("approval_status") or "approved").lower()
    if approval_status == "approved":
        return
    if approval_status == "pending":
        raise _forbidden("Your account is pending admin approval")
    raise _forbidden("Your account was not approved by admin")


def _require_http_user(request: Request, expected_role: str | None = None) -> dict:
    user = _current_user_from_request(request)
    if not user:
        raise _unauthorized()
    if expected_role and user["role"] != expected_role:
        raise _forbidden("บทบาทของบัญชีนี้ไม่ตรงกับหน้าที่กำลังใช้งาน")
    _ensure_user_approved(user)
    return user


def _dashboard_path(role: str) -> str:
    if role == "teacher":
        return "/teacher"
    if role == "student":
        return "/student"
    return "/admin"


def _validate_role(role: str, allow_admin: bool = False) -> str:
    normalized = (role or "").strip().lower()
    allowed_roles = {"teacher", "student"}
    if allow_admin:
        allowed_roles.add("admin")
    if normalized not in allowed_roles:
        allowed_text = ", ".join(sorted(allowed_roles))
        raise _bad_request(f"role must be one of: {allowed_text}")
    if False:
        raise _bad_request("role ต้องเป็น teacher หรือ student")
    return normalized


def _validate_auth_fields(username: str, password: str, display_name: str | None = None) -> None:
    normalized_username = (username or "").strip().lower()
    if not USERNAME_PATTERN.fullmatch(normalized_username):
        raise _bad_request("ชื่อผู้ใช้ต้องเป็น a-z, 0-9 หรือ . _ - และยาว 3-50 ตัวอักษร")
    if len(password or "") < 6:
        raise _bad_request("รหัสผ่านต้องยาวอย่างน้อย 6 ตัวอักษร")
    if display_name is not None and not display_name.strip():
        raise _bad_request("กรุณากรอกชื่อที่ใช้แสดง")


def _resolve_student_id(room_code: str, user_id: str, student_id: str | None) -> str:
    if student_id:
        return student_id
    student = database.find_student_by_user(room_code, user_id)
    if not student:
        raise _bad_request("กรุณาเข้าห้องเรียนก่อน")
    return student["id"]


@app.get("/", include_in_schema=False)
def home(request: Request) -> Response:
    user = _current_user_from_request(request)
    if not user:
        return RedirectResponse(url="/login")
    return RedirectResponse(url=_dashboard_path(user["role"]))


@app.get("/login", include_in_schema=False)
def login_page(request: Request) -> Response:
    user = _current_user_from_request(request)
    if user:
        if user["role"] == "admin" or user.get("approval_status") == "approved":
            return RedirectResponse(url=_dashboard_path(user["role"]))
    return FileResponse(STATIC_DIR / "login.html")


@app.get("/teacher", include_in_schema=False)
def teacher_page(request: Request) -> Response:
    user = _current_user_from_request(request)
    if not user:
        return RedirectResponse(url="/login?role=teacher")
    if user["role"] != "teacher":
        return RedirectResponse(url=_dashboard_path(user["role"]))
    if user.get("approval_status") != "approved":
        return RedirectResponse(url="/login?role=teacher")
    return FileResponse(STATIC_DIR / "teacher.html")


@app.get("/student", include_in_schema=False)
def student_page(request: Request) -> Response:
    user = _current_user_from_request(request)
    if not user:
        return RedirectResponse(url="/login?role=student")
    if user["role"] != "student":
        return RedirectResponse(url=_dashboard_path(user["role"]))
    if user.get("approval_status") != "approved":
        return RedirectResponse(url="/login?role=student")
    return FileResponse(STATIC_DIR / "student.html")


@app.get("/admin", include_in_schema=False)
def admin_page(request: Request) -> Response:
    user = _current_user_from_request(request)
    if not user:
        return RedirectResponse(url="/login?role=admin")
    if user["role"] != "admin":
        return RedirectResponse(url=_dashboard_path(user["role"]))
    return FileResponse(STATIC_DIR / "admin.html")


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/api/auth/register")
async def register(payload: AuthRegisterRequest) -> Response:
    role = _validate_role(payload.role)
    _validate_auth_fields(payload.username, payload.password, payload.display_name)

    user = database.create_user(
        username=payload.username,
        password_hash=hash_password(payload.password),
        role=role,
        display_name=payload.display_name.strip(),
        approval_status="pending",
    )
    return JSONResponse(
        {
            "user": _public_user(user),
            "requires_approval": True,
            "message": "Registration submitted. Please wait for admin approval.",
        },
        status_code=202,
    )


@app.post("/api/auth/login")
async def login(payload: AuthLoginRequest) -> Response:
    role = _validate_role(payload.role, allow_admin=True)
    _validate_auth_fields(payload.username, payload.password)

    user = database.get_user_by_username(payload.username)
    if not user or not verify_password(payload.password, user["password_hash"]):
        raise _unauthorized("ชื่อผู้ใช้หรือรหัสผ่านไม่ถูกต้อง")
    if user["role"] != role:
        raise _forbidden("บัญชีนี้ไม่ใช่ประเภทที่คุณเลือก")

    _ensure_user_approved(user)
    session = database.create_session(user["id"], SESSION_MAX_AGE)
    public_user = _public_user(user)
    response = JSONResponse({"user": public_user})
    _set_session_cookie(response, session["token"])
    return response


@app.post("/api/auth/logout")
async def logout(request: Request) -> Response:
    token = request.cookies.get(SESSION_COOKIE_NAME)
    database.delete_session(token)
    response = JSONResponse({"status": "logged_out"})
    _clear_session_cookie(response)
    return response


@app.get("/api/auth/session")
async def auth_session(request: Request) -> dict:
    user = _require_http_user(request)
    return {"user": _public_user(user)}


@app.get("/api/admin/state")
async def admin_state(request: Request) -> dict:
    _require_http_user(request, expected_role="admin")
    return database.get_admin_state()


@app.post("/api/admin/users/{user_id}/approve")
async def approve_user(user_id: str, request: Request) -> dict:
    admin_user = _require_http_user(request, expected_role="admin")
    try:
        reviewed_user = database.set_user_approval(user_id, "approved", admin_user["id"])
        return {"user": reviewed_user, "state": database.get_admin_state()}
    except KeyError as exc:
        raise _not_found("User not found") from exc
    except ValueError as exc:
        raise _bad_request(str(exc)) from exc


@app.post("/api/admin/users/{user_id}/reject")
async def reject_user(user_id: str, request: Request) -> dict:
    admin_user = _require_http_user(request, expected_role="admin")
    try:
        reviewed_user = database.set_user_approval(user_id, "rejected", admin_user["id"])
        return {"user": reviewed_user, "state": database.get_admin_state()}
    except KeyError as exc:
        raise _not_found("User not found") from exc
    except ValueError as exc:
        raise _bad_request(str(exc)) from exc


@app.post("/api/rooms")
async def create_room(request: Request, payload: RoomCreateRequest) -> dict:
    user = _require_http_user(request, expected_role="teacher")
    teacher_label = (payload.teacher_label or "").strip()
    if not teacher_label or teacher_label == "ครู":
        teacher_label = user["display_name"]
    room = database.create_room(
        teacher_label,
        teacher_user_id=user["id"],
    )
    return {"room": room}


@app.get("/api/rooms/{room_code}/state")
async def get_room_state(
    room_code: str,
    request: Request,
    role: str = Query(default="teacher"),
    student_id: str | None = Query(default=None),
) -> dict:
    normalized_role = _validate_role(role)
    try:
        if normalized_role == "teacher":
            user = _require_http_user(request, expected_role="teacher")
            return database.get_teacher_state(
                room_code,
                online_student_ids=manager.online_student_ids(room_code.strip().upper()),
                teacher_user_id=user["id"],
            )

        user = _require_http_user(request, expected_role="student")
        resolved_student_id = _resolve_student_id(room_code, user["id"], student_id)
        return database.get_student_state(room_code, resolved_student_id, user_id=user["id"])
    except KeyError as exc:
        raise _not_found(_lookup_key_error(exc)) from exc
    except PermissionError as exc:
        raise _forbidden(_lookup_permission_error(exc)) from exc


@app.post("/api/rooms/{room_code}/students")
async def join_student(room_code: str, request: Request, payload: StudentJoinRequest) -> dict:
    user = _require_http_user(request, expected_role="student")
    name = (payload.name or user["display_name"]).strip() or user["display_name"]
    try:
        student = database.join_student(room_code, name, user_id=user["id"])
        await manager.push_room_state(room_code)
        return {
            "student": student,
            "state": database.get_student_state(room_code, student["id"], user_id=user["id"]),
        }
    except ValueError as exc:
        raise _bad_request(str(exc)) from exc
    except KeyError as exc:
        raise _not_found(_lookup_key_error(exc)) from exc
    except PermissionError as exc:
        raise _forbidden(_lookup_permission_error(exc)) from exc


@app.post("/api/rooms/{room_code}/students/{student_id}/group")
async def update_student_group(
    room_code: str,
    student_id: str,
    request: Request,
    payload: StudentGroupUpdateRequest,
) -> dict:
    user = _require_http_user(request, expected_role="teacher")
    try:
        student = database.assign_student_group(
            room_code=room_code,
            student_id=student_id,
            group_label=payload.group_label,
            teacher_user_id=user["id"],
        )
        await manager.push_room_state(room_code)
        return {"student": student}
    except KeyError as exc:
        raise _not_found(_lookup_key_error(exc)) from exc
    except PermissionError as exc:
        raise _forbidden(_lookup_permission_error(exc)) from exc


@app.post("/api/rooms/{room_code}/questions")
async def create_question(room_code: str, request: Request, payload: QuestionCreateRequest) -> dict:
    user = _require_http_user(request, expected_role="teacher")
    try:
        question = database.create_question(
            room_code=room_code,
            prompt=payload.prompt,
            options=payload.options,
            correct_index=payload.correct_index,
            points=payload.points,
            tags=payload.tags,
            audience_type=payload.audience_type,
            target_group=payload.target_group,
            target_student_ids=payload.target_student_ids,
            scheduled_for=payload.scheduled_for,
            time_limit_seconds=payload.time_limit_seconds,
            teacher_user_id=user["id"],
        )
        await manager.push_room_state(room_code)
        return {"question": question}
    except ValueError as exc:
        raise _bad_request(str(exc)) from exc
    except KeyError as exc:
        raise _not_found(_lookup_key_error(exc)) from exc
    except PermissionError as exc:
        raise _forbidden(_lookup_permission_error(exc)) from exc


@app.post("/api/rooms/{room_code}/questions/{question_id}/answers")
async def submit_answer(
    room_code: str,
    question_id: str,
    request: Request,
    payload: AnswerCreateRequest,
) -> dict:
    user = _require_http_user(request, expected_role="student")
    resolved_student_id = _resolve_student_id(room_code, user["id"], payload.student_id)
    try:
        answer = database.submit_answer(
            room_code=room_code,
            question_id=question_id,
            student_id=resolved_student_id,
            option_id=payload.option_id,
            user_id=user["id"],
        )
        await manager.push_room_state(room_code)
        return {"answer": answer}
    except ValueError as exc:
        raise _bad_request(str(exc)) from exc
    except KeyError as exc:
        raise _not_found(_lookup_key_error(exc)) from exc
    except PermissionError as exc:
        raise _forbidden(_lookup_permission_error(exc)) from exc


@app.post("/api/rooms/{room_code}/questions/{question_id}/close")
async def close_question(room_code: str, question_id: str, request: Request) -> dict:
    user = _require_http_user(request, expected_role="teacher")
    try:
        database.close_question_for_teacher(room_code, question_id, user["id"])
        await manager.push_room_state(room_code)
        return {"status": "closed"}
    except KeyError as exc:
        raise _not_found(_lookup_key_error(exc)) from exc
    except PermissionError as exc:
        raise _forbidden(_lookup_permission_error(exc)) from exc


@app.get("/api/rooms/{room_code}/report.csv")
async def export_report(room_code: str, request: Request) -> StreamingResponse:
    user = _require_http_user(request, expected_role="teacher")
    try:
        csv_text = database.create_report_csv(room_code, teacher_user_id=user["id"])
    except KeyError as exc:
        raise _not_found(_lookup_key_error(exc)) from exc
    except PermissionError as exc:
        raise _forbidden(_lookup_permission_error(exc)) from exc

    filename = f"classroom-report-{room_code.strip().upper()}.csv"
    return StreamingResponse(
        iter([csv_text.encode("utf-8-sig")]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.websocket("/ws/{room_code}")
async def websocket_endpoint(
    websocket: WebSocket,
    room_code: str,
    role: str = Query(...),
    student_id: str | None = Query(default=None),
) -> None:
    normalized = room_code.strip().upper()
    normalized_role = (role or "").strip().lower()
    user = _current_user_from_websocket(websocket)

    if not user:
        await websocket.close(code=4401, reason="unauthorized")
        return

    try:
        _ensure_user_approved(user)
        if normalized_role == "teacher":
            if user["role"] != "teacher":
                await websocket.close(code=4403, reason="forbidden")
                return

            database.get_teacher_state(
                normalized,
                online_student_ids=manager.online_student_ids(normalized),
                teacher_user_id=user["id"],
            )
            await manager.register_teacher(normalized, websocket)
            await manager.push_room_state(normalized)
            while True:
                await websocket.receive_text()

        if normalized_role == "student":
            if user["role"] != "student":
                await websocket.close(code=4403, reason="forbidden")
                return

            resolved_student_id = _resolve_student_id(normalized, user["id"], student_id)
            database.get_student_state(normalized, resolved_student_id, user_id=user["id"])
            await manager.register_student(normalized, resolved_student_id, websocket)
            await manager.push_room_state(normalized)
            while True:
                await websocket.receive_text()

        await websocket.close(code=4400, reason="invalid_role")
    except WebSocketDisconnect:
        if normalized_role == "teacher":
            manager.disconnect_teacher(normalized, websocket)
        elif user["role"] == "student":
            resolved_student_id = student_id or ""
            lookup = database.find_student_by_user(normalized, user["id"])
            if lookup:
                resolved_student_id = lookup["id"]
            if resolved_student_id:
                manager.disconnect_student(normalized, resolved_student_id, websocket)
        await manager.push_room_state(normalized)
    except (KeyError, ValueError):
        await websocket.close(code=4404, reason="not_found")
    except PermissionError:
        await websocket.close(code=4403, reason="forbidden")
    except HTTPException:
        await websocket.close(code=4400, reason="bad_request")
    except Exception:
        if normalized_role == "teacher":
            manager.disconnect_teacher(normalized, websocket)
        elif user["role"] == "student":
            lookup = database.find_student_by_user(normalized, user["id"])
            if lookup:
                manager.disconnect_student(normalized, lookup["id"], websocket)
        await manager.push_room_state(normalized)
        raise
