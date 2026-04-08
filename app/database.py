from __future__ import annotations

import csv
import io
import json
import random
import sqlite3
import string
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def parse_timestamp(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=timezone.utc)
        return parsed
    except ValueError:
        return None


def elapsed_seconds(start_value: str | None, end_value: str | None) -> float | None:
    start = parse_timestamp(start_value)
    end = parse_timestamp(end_value)
    if not start or not end:
        return None
    return max(0.0, (end - start).total_seconds())


def normalize_tags(tags: Iterable[str] | None) -> list[str]:
    normalized: list[str] = []
    seen: set[str] = set()

    for raw_tag in tags or []:
        clean_tag = " ".join(str(raw_tag or "").strip().split())
        if not clean_tag:
            continue
        key = clean_tag.casefold()
        if key in seen:
            continue
        seen.add(key)
        normalized.append(clean_tag[:40])
        if len(normalized) >= 6:
            break

    return normalized


def dump_tags(tags: Iterable[str] | None) -> str:
    return json.dumps(normalize_tags(tags), ensure_ascii=False)


def load_tags(raw_value: str | None) -> list[str]:
    if not raw_value:
        return []
    try:
        loaded = json.loads(raw_value)
    except json.JSONDecodeError:
        return []
    if not isinstance(loaded, list):
        return []
    return normalize_tags(loaded)


GROUP_LABELS = tuple("ABCDEFG")


def normalize_group_label(value: str | None) -> str | None:
    clean_value = (value or "").strip().upper()
    if not clean_value:
        return None
    if clean_value not in GROUP_LABELS:
        return None
    return clean_value


def normalize_identifier_list(values: Iterable[str] | None, max_items: int = 200) -> list[str]:
    normalized: list[str] = []
    seen: set[str] = set()

    for raw_value in values or []:
        clean_value = str(raw_value or "").strip()
        if not clean_value or clean_value in seen:
            continue
        seen.add(clean_value)
        normalized.append(clean_value[:64])
        if len(normalized) >= max_items:
            break

    return normalized


def dump_identifier_list(values: Iterable[str] | None) -> str:
    return json.dumps(normalize_identifier_list(values), ensure_ascii=False)


def load_identifier_list(raw_value: str | None) -> list[str]:
    if not raw_value:
        return []
    try:
        loaded = json.loads(raw_value)
    except json.JSONDecodeError:
        return []
    if not isinstance(loaded, list):
        return []
    return normalize_identifier_list(loaded)


class Database:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self._lock = threading.Lock()
        self.conn = sqlite3.connect(db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self.conn.executescript(
                """
                PRAGMA foreign_keys = ON;

                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY,
                    username TEXT NOT NULL UNIQUE,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL,
                    display_name TEXT NOT NULL,
                    approval_status TEXT NOT NULL DEFAULT 'approved',
                    reviewed_at TEXT,
                    reviewed_by TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS sessions (
                    token TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS rooms (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    code TEXT NOT NULL UNIQUE,
                    teacher_label TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS students (
                    id TEXT PRIMARY KEY,
                    room_id INTEGER NOT NULL REFERENCES rooms(id) ON DELETE CASCADE,
                    name TEXT NOT NULL,
                    joined_at TEXT NOT NULL,
                    group_label TEXT,
                    user_id TEXT
                );

                CREATE TABLE IF NOT EXISTS questions (
                    id TEXT PRIMARY KEY,
                    room_id INTEGER NOT NULL REFERENCES rooms(id) ON DELETE CASCADE,
                    prompt TEXT NOT NULL,
                    points INTEGER NOT NULL,
                    correct_option_id TEXT NOT NULL,
                    tags_text TEXT NOT NULL DEFAULT '[]',
                    status TEXT NOT NULL DEFAULT 'open',
                    time_limit_seconds INTEGER,
                    scheduled_for TEXT,
                    activated_at TEXT,
                    audience_type TEXT NOT NULL DEFAULT 'all',
                    target_group TEXT,
                    target_student_ids_text TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL,
                    closed_at TEXT
                );

                CREATE TABLE IF NOT EXISTS options (
                    id TEXT PRIMARY KEY,
                    question_id TEXT NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
                    label TEXT NOT NULL,
                    text TEXT NOT NULL,
                    position INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS answers (
                    id TEXT PRIMARY KEY,
                    question_id TEXT NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
                    student_id TEXT NOT NULL REFERENCES students(id) ON DELETE CASCADE,
                    option_id TEXT NOT NULL REFERENCES options(id) ON DELETE CASCADE,
                    is_correct INTEGER NOT NULL,
                    score_awarded INTEGER NOT NULL,
                    answered_at TEXT NOT NULL,
                    UNIQUE(question_id, student_id)
                );

                CREATE TABLE IF NOT EXISTS teacher_student_links (
                    teacher_user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    student_user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    linked_at TEXT NOT NULL,
                    last_room_id INTEGER REFERENCES rooms(id) ON DELETE SET NULL,
                    PRIMARY KEY (teacher_user_id, student_user_id)
                );
                """
            )
            self._ensure_column("users", "approval_status", "TEXT NOT NULL DEFAULT 'approved'")
            self._ensure_column("users", "reviewed_at", "TEXT")
            self._ensure_column("users", "reviewed_by", "TEXT")
            self._ensure_column("questions", "tags_text", "TEXT NOT NULL DEFAULT '[]'")
            self._ensure_column("questions", "scheduled_for", "TEXT")
            self._ensure_column("questions", "activated_at", "TEXT")
            self._ensure_column("questions", "audience_type", "TEXT NOT NULL DEFAULT 'all'")
            self._ensure_column("questions", "target_group", "TEXT")
            self._ensure_column(
                "questions",
                "target_student_ids_text",
                "TEXT NOT NULL DEFAULT '[]'",
            )
            self._ensure_column("rooms", "teacher_user_id", "TEXT")
            self._ensure_column("students", "group_label", "TEXT")
            self._ensure_column("students", "user_id", "TEXT")
            self.conn.execute(
                "UPDATE questions SET tags_text = '[]' WHERE tags_text IS NULL OR trim(tags_text) = ''"
            )
            self.conn.execute(
                """
                UPDATE questions
                SET target_student_ids_text = '[]'
                WHERE target_student_ids_text IS NULL OR trim(target_student_ids_text) = ''
                """
            )
            self.conn.execute(
                """
                UPDATE questions
                SET audience_type = 'all'
                WHERE audience_type IS NULL OR trim(audience_type) = ''
                """
            )
            self.conn.execute(
                "UPDATE students SET group_label = NULL WHERE group_label IS NOT NULL AND trim(group_label) = ''"
            )
            self.conn.execute(
                """
                UPDATE questions
                SET activated_at = created_at
                WHERE activated_at IS NULL AND status IN ('open', 'closed')
                """
            )
            self.conn.commit()
        self._ensure_default_admin()

    def _ensure_column(self, table_name: str, column_name: str, column_type: str) -> None:
        rows = self.conn.execute(f"PRAGMA table_info({table_name})").fetchall()
        column_names = {row["name"] for row in rows}
        if column_name in column_names:
            return
        self.conn.execute(
            f"ALTER TABLE {table_name} ADD COLUMN {column_name} {column_type}"
        )

    def create_user(
        self,
        username: str,
        password_hash: str,
        role: str,
        display_name: str,
        approval_status: str = "pending",
        reviewed_at: str | None = None,
        reviewed_by: str | None = None,
    ) -> dict:
        normalized_username = username.strip().lower()
        clean_display_name = display_name.strip()

        with self._lock:
            existing = self.conn.execute(
                "SELECT id FROM users WHERE username = ? LIMIT 1",
                (normalized_username,),
            ).fetchone()
            if existing:
                raise ValueError("ชื่อผู้ใช้นี้ถูกใช้งานแล้ว")

            user_id = uuid.uuid4().hex
            created_at = utc_now()
            self.conn.execute(
                """
                INSERT INTO users (
                    id,
                    username,
                    password_hash,
                    role,
                    display_name,
                    approval_status,
                    reviewed_at,
                    reviewed_by,
                    created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    normalized_username,
                    password_hash,
                    role,
                    clean_display_name,
                    approval_status,
                    reviewed_at,
                    reviewed_by,
                    created_at,
                ),
            )
            self.conn.commit()

        return {
            "id": user_id,
            "username": normalized_username,
            "role": role,
            "display_name": clean_display_name,
            "approval_status": approval_status,
            "reviewed_at": reviewed_at,
            "reviewed_by": reviewed_by,
            "created_at": created_at,
        }

    def get_user_by_username(self, username: str) -> dict | None:
        row = self.conn.execute(
            """
            SELECT
                id,
                username,
                password_hash,
                role,
                display_name,
                approval_status,
                reviewed_at,
                reviewed_by,
                created_at
            FROM users
            WHERE username = ?
            LIMIT 1
            """,
            (username.strip().lower(),),
        ).fetchone()
        return self._serialize_user_row(row) if row else None

    def get_user_by_id(self, user_id: str) -> dict | None:
        row = self.conn.execute(
            """
            SELECT
                id,
                username,
                password_hash,
                role,
                display_name,
                approval_status,
                reviewed_at,
                reviewed_by,
                created_at
            FROM users
            WHERE id = ?
            LIMIT 1
            """,
            (user_id,),
        ).fetchone()
        return self._serialize_user_row(row) if row else None

    def create_session(self, user_id: str, max_age_seconds: int = 1209600) -> dict:
        created_at_dt = datetime.now(timezone.utc)
        created_at = created_at_dt.isoformat()
        expires_at = (created_at_dt + timedelta(seconds=max_age_seconds)).isoformat()
        token = uuid.uuid4().hex + uuid.uuid4().hex

        with self._lock:
            self.conn.execute(
                """
                INSERT INTO sessions (token, user_id, created_at, expires_at)
                VALUES (?, ?, ?, ?)
                """,
                (token, user_id, created_at, expires_at),
            )
            self.conn.commit()

        return {
            "token": token,
            "user_id": user_id,
            "created_at": created_at,
            "expires_at": expires_at,
        }

    def get_user_by_session(self, token: str | None) -> dict | None:
        if not token:
            return None

        row = self.conn.execute(
            """
            SELECT
                s.token,
                s.created_at AS session_created_at,
                s.expires_at AS session_expires_at,
                u.id,
                u.username,
                u.password_hash,
                u.role,
                u.display_name,
                u.approval_status,
                u.reviewed_at,
                u.reviewed_by,
                u.created_at
            FROM sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.token = ?
            LIMIT 1
            """,
            (token,),
        ).fetchone()
        if not row:
            return None

        expires_at = parse_timestamp(row["session_expires_at"])
        now = datetime.now(timezone.utc)
        if not expires_at or expires_at <= now:
            self.delete_session(token)
            return None

        return {
            "id": row["id"],
            "username": row["username"],
            "password_hash": row["password_hash"],
            "role": row["role"],
            "display_name": row["display_name"],
            "approval_status": row["approval_status"],
            "reviewed_at": row["reviewed_at"],
            "reviewed_by": row["reviewed_by"],
            "created_at": row["created_at"],
            "session": {
                "token": row["token"],
                "created_at": row["session_created_at"],
                "expires_at": row["session_expires_at"],
            },
        }

    def delete_session(self, token: str | None) -> None:
        if not token:
            return
        with self._lock:
            self.conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
            self.conn.commit()

    def find_student_by_user(self, room_code: str, user_id: str) -> dict | None:
        room = self._room_row(room_code)
        row = self.conn.execute(
            """
            SELECT id, name, user_id
            FROM students
            WHERE room_id = ? AND user_id = ?
            LIMIT 1
            """,
            (room["id"], user_id),
        ).fetchone()
        if not row:
            return None
        return {"id": row["id"], "name": row["name"], "user_id": row["user_id"]}

    def _serialize_user_row(self, row: sqlite3.Row) -> dict:
        return {
            "id": row["id"],
            "username": row["username"],
            "password_hash": row["password_hash"],
            "role": row["role"],
            "display_name": row["display_name"],
            "approval_status": row["approval_status"],
            "reviewed_at": row["reviewed_at"],
            "reviewed_by": row["reviewed_by"],
            "created_at": row["created_at"],
        }

    def _serialize_admin_user_row(self, row: sqlite3.Row) -> dict:
        return {
            "id": row["id"],
            "username": row["username"],
            "role": row["role"],
            "display_name": row["display_name"],
            "approval_status": row["approval_status"],
            "reviewed_at": row["reviewed_at"],
            "reviewed_by_name": row["reviewed_by_name"],
            "created_at": row["created_at"],
        }

    def _ensure_default_admin(self) -> None:
        existing = self.conn.execute(
            """
            SELECT id
            FROM users
            WHERE role = 'admin'
            LIMIT 1
            """
        ).fetchone()
        if existing:
            return

        from app.security import hash_password

        admin_id = uuid.uuid4().hex
        created_at = utc_now()
        with self._lock:
            self.conn.execute(
                """
                INSERT INTO users (
                    id,
                    username,
                    password_hash,
                    role,
                    display_name,
                    approval_status,
                    reviewed_at,
                    reviewed_by,
                    created_at
                )
                VALUES (?, ?, ?, 'admin', ?, 'approved', ?, ?, ?)
                """,
                (
                    admin_id,
                    "admin",
                    hash_password("admin123456"),
                    "System Admin",
                    created_at,
                    admin_id,
                    created_at,
                ),
            )
            self.conn.commit()

    def get_admin_state(self) -> dict:
        rows = self.conn.execute(
            """
            SELECT
                u.id,
                u.username,
                u.role,
                u.display_name,
                u.approval_status,
                u.reviewed_at,
                u.created_at,
                reviewer.display_name AS reviewed_by_name
            FROM users u
            LEFT JOIN users reviewer ON reviewer.id = u.reviewed_by
            ORDER BY
                CASE u.approval_status
                    WHEN 'pending' THEN 0
                    WHEN 'approved' THEN 1
                    ELSE 2
                END,
                u.created_at DESC
            """
        ).fetchall()

        pending_users = [
            self._serialize_admin_user_row(row)
            for row in rows
            if row["role"] != "admin" and row["approval_status"] == "pending"
        ]
        recent_users = [
            self._serialize_admin_user_row(row)
            for row in rows
            if row["role"] != "admin"
        ][:18]

        return {
            "summary": {
                "total_users": len(rows),
                "pending_users": sum(1 for row in rows if row["approval_status"] == "pending"),
                "approved_users": sum(1 for row in rows if row["approval_status"] == "approved"),
                "rejected_users": sum(1 for row in rows if row["approval_status"] == "rejected"),
                "teachers": sum(1 for row in rows if row["role"] == "teacher"),
                "students": sum(1 for row in rows if row["role"] == "student"),
                "admins": sum(1 for row in rows if row["role"] == "admin"),
            },
            "pending_users": pending_users,
            "recent_users": recent_users,
        }

    def set_user_approval(
        self,
        user_id: str,
        approval_status: str,
        admin_user_id: str,
    ) -> dict:
        normalized_status = (approval_status or "").strip().lower()
        if normalized_status not in {"approved", "rejected"}:
            raise ValueError("invalid_approval_status")

        row = self.conn.execute(
            """
            SELECT id, role
            FROM users
            WHERE id = ?
            LIMIT 1
            """,
            (user_id,),
        ).fetchone()
        if not row:
            raise KeyError("user_not_found")
        if row["role"] == "admin":
            raise ValueError("cannot_review_admin")

        reviewed_at = utc_now()
        with self._lock:
            self.conn.execute(
                """
                UPDATE users
                SET approval_status = ?, reviewed_at = ?, reviewed_by = ?
                WHERE id = ?
                """,
                (normalized_status, reviewed_at, admin_user_id, user_id),
            )
            self.conn.commit()

        updated = self.conn.execute(
            """
            SELECT
                u.id,
                u.username,
                u.role,
                u.display_name,
                u.approval_status,
                u.reviewed_at,
                u.created_at,
                reviewer.display_name AS reviewed_by_name
            FROM users u
            LEFT JOIN users reviewer ON reviewer.id = u.reviewed_by
            WHERE u.id = ?
            LIMIT 1
            """,
            (user_id,),
        ).fetchone()
        return self._serialize_admin_user_row(updated)

    def student_linked_teachers(self, student_user_id: str | None) -> list[dict]:
        if not student_user_id:
            return []

        rows = self.conn.execute(
            """
            SELECT
                u.id,
                u.display_name,
                u.username,
                l.linked_at,
                r.code AS room_code
            FROM teacher_student_links l
            JOIN users u ON u.id = l.teacher_user_id
            LEFT JOIN rooms r ON r.id = l.last_room_id
            WHERE l.student_user_id = ?
            ORDER BY u.display_name COLLATE NOCASE, u.username COLLATE NOCASE
            """,
            (student_user_id,),
        ).fetchall()

        return [
            {
                "id": row["id"],
                "display_name": row["display_name"],
                "username": row["username"],
                "linked_at": row["linked_at"],
                "last_room_code": row["room_code"],
            }
            for row in rows
        ]

    def _teacher_linked_student_count(self, teacher_user_id: str | None) -> int:
        if not teacher_user_id:
            return 0
        row = self.conn.execute(
            """
            SELECT COUNT(*) AS total
            FROM teacher_student_links
            WHERE teacher_user_id = ?
            """,
            (teacher_user_id,),
        ).fetchone()
        return int(row["total"]) if row else 0

    def _backfill_teacher_student_links(
        self,
        room_id: int,
        teacher_user_id: str | None,
    ) -> None:
        if not teacher_user_id:
            return

        rows = self.conn.execute(
            """
            SELECT DISTINCT user_id
            FROM students
            WHERE room_id = ? AND user_id IS NOT NULL
            """,
            (room_id,),
        ).fetchall()
        for row in rows:
            self._link_teacher_student(teacher_user_id, row["user_id"], room_id)

    def _link_teacher_student(
        self,
        teacher_user_id: str | None,
        student_user_id: str | None,
        room_id: int,
    ) -> None:
        if not teacher_user_id or not student_user_id:
            return

        with self._lock:
            self.conn.execute(
                """
                INSERT INTO teacher_student_links (
                    teacher_user_id,
                    student_user_id,
                    linked_at,
                    last_room_id
                )
                VALUES (?, ?, ?, ?)
                ON CONFLICT(teacher_user_id, student_user_id) DO UPDATE SET
                    last_room_id = excluded.last_room_id
                """,
                (teacher_user_id, student_user_id, utc_now(), room_id),
            )
            self.conn.commit()

    def create_room(self, teacher_label: str = "ครู", teacher_user_id: str | None = None) -> dict:
        teacher_label = (teacher_label or "ครู").strip() or "ครู"
        created_at = utc_now()

        with self._lock:
            code = self._generate_room_code()
            self.conn.execute(
                """
                INSERT INTO rooms (code, teacher_label, created_at, teacher_user_id)
                VALUES (?, ?, ?, ?)
                """,
                (code, teacher_label, created_at, teacher_user_id),
            )
            self.conn.commit()

        return {
            "code": code,
            "teacher_label": teacher_label,
            "created_at": created_at,
            "teacher_user_id": teacher_user_id,
        }

    def join_student(
        self,
        room_code: str,
        name: str,
        user_id: str | None = None,
    ) -> dict:
        room = self._room_row(room_code)
        clean_name = (name or "").strip()
        if not clean_name:
            raise ValueError("กรุณากรอกชื่อนักเรียน")

        student_payload: dict | None = None
        with self._lock:
            if user_id:
                existing_by_user = self.conn.execute(
                    """
                    SELECT id, name, user_id, group_label
                    FROM students
                    WHERE room_id = ? AND user_id = ?
                    LIMIT 1
                    """,
                    (room["id"], user_id),
                ).fetchone()
                if existing_by_user:
                    if existing_by_user["name"] != clean_name:
                        self.conn.execute(
                            "UPDATE students SET name = ? WHERE id = ?",
                            (clean_name, existing_by_user["id"]),
                        )
                        self.conn.commit()
                    student_payload = {
                        "id": existing_by_user["id"],
                        "name": clean_name,
                        "user_id": user_id,
                        "group_label": normalize_group_label(existing_by_user["group_label"]),
                    }

            existing = self.conn.execute(
                """
                SELECT id, name, user_id, group_label
                FROM students
                WHERE room_id = ? AND lower(name) = lower(?)
                LIMIT 1
                """,
                (room["id"], clean_name),
            ).fetchone()

            if existing:
                if existing["user_id"] and user_id and existing["user_id"] != user_id:
                    existing = None
                else:
                    if user_id and existing["user_id"] != user_id:
                        self.conn.execute(
                            "UPDATE students SET user_id = ? WHERE id = ?",
                            (user_id, existing["id"]),
                        )
                        self.conn.commit()
                    student_payload = {
                        "id": existing["id"],
                        "name": existing["name"],
                        "user_id": user_id or existing["user_id"],
                        "group_label": normalize_group_label(existing["group_label"]),
                    }

            if not existing:
                student_id = uuid.uuid4().hex
                self.conn.execute(
                    """
                    INSERT INTO students (id, room_id, name, joined_at, user_id)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (student_id, room["id"], clean_name, utc_now(), user_id),
                )
                self.conn.commit()
                student_payload = {
                    "id": student_id,
                    "name": clean_name,
                    "user_id": user_id,
                    "group_label": None,
                }

        self._link_teacher_student(room["teacher_user_id"], user_id, room["id"])
        return student_payload or {
            "id": student_id,
            "name": clean_name,
            "user_id": user_id,
            "group_label": None,
        }

    def assign_student_group(
        self,
        room_code: str,
        student_id: str,
        group_label: str | None,
        teacher_user_id: str,
    ) -> dict:
        room = self._ensure_teacher_room_access(self._room_row(room_code), teacher_user_id)
        normalized_group = normalize_group_label(group_label)
        with self._lock:
            student = self.conn.execute(
                """
                SELECT id, name, user_id
                FROM students
                WHERE id = ? AND room_id = ?
                LIMIT 1
                """,
                (student_id, room["id"]),
            ).fetchone()
            if not student:
                raise KeyError("student_not_found")

            self.conn.execute(
                "UPDATE students SET group_label = ? WHERE id = ?",
                (normalized_group, student["id"]),
            )
            self.conn.commit()

        return {
            "id": student["id"],
            "name": student["name"],
            "user_id": student["user_id"],
            "group_label": normalized_group,
        }

    def create_question(
        self,
        room_code: str,
        prompt: str,
        options: list[str],
        correct_index: int,
        points: int,
        tags: Iterable[str] | None = None,
        audience_type: str = "all",
        target_group: str | None = None,
        target_student_ids: Iterable[str] | None = None,
        scheduled_for: str | None = None,
        time_limit_seconds: int | None = None,
        teacher_user_id: str | None = None,
    ) -> dict:
        room = self._room_row(room_code)
        if teacher_user_id:
            room = self._ensure_teacher_room_access(room, teacher_user_id)
        clean_prompt = (prompt or "").strip()
        clean_options = [(option or "").strip() for option in options]
        clean_tags = normalize_tags(tags)
        normalized_audience_type = (audience_type or "all").strip().lower()
        normalized_target_group = normalize_group_label(target_group)
        normalized_target_student_ids = normalize_identifier_list(target_student_ids)

        if not clean_prompt:
            raise ValueError("กรุณากรอกคำถาม")
        if len(clean_options) < 2:
            raise ValueError("คำถามต้องมีตัวเลือกอย่างน้อย 2 ข้อ")
        if any(not option for option in clean_options):
            raise ValueError("กรุณากรอกข้อความตัวเลือกให้ครบทุกข้อ")
        if correct_index < 0 or correct_index >= len(clean_options):
            raise ValueError("ตัวเลือกคำตอบที่ถูกต้องไม่ถูกต้อง")
        if points <= 0:
            raise ValueError("คะแนนต้องมากกว่า 0")
        if normalized_audience_type not in {"all", "group", "students"}:
            raise ValueError("รูปแบบการส่งคำถามไม่ถูกต้อง")

        room_students = self._room_students(room["id"])
        valid_student_ids = {student["id"] for student in room_students}
        if normalized_audience_type == "group":
            if not normalized_target_group:
                raise ValueError("กรุณาเลือกกลุ่มเป้าหมาย A-G")
        elif normalized_audience_type == "students":
            if not normalized_target_student_ids:
                raise ValueError("กรุณาเลือกนักเรียนอย่างน้อย 1 คน")
            missing_student_ids = [
                student_id
                for student_id in normalized_target_student_ids
                if student_id not in valid_student_ids
            ]
            if missing_student_ids:
                raise ValueError("มีนักเรียนที่เลือกไม่อยู่ในห้องนี้")
        else:
            normalized_target_group = None
            normalized_target_student_ids = []

        question_id = uuid.uuid4().hex
        option_rows: list[tuple[str, str, str, str, int]] = []
        labels = string.ascii_uppercase

        for index, option_text in enumerate(clean_options):
            option_id = uuid.uuid4().hex
            option_rows.append((option_id, question_id, labels[index], option_text, index))

        correct_option_id = option_rows[correct_index][0]
        timestamp = utc_now()
        now = parse_timestamp(timestamp)
        scheduled_at = parse_timestamp(scheduled_for)
        status = "open"
        activated_at = timestamp
        normalized_scheduled_for = None

        if scheduled_for:
            if not scheduled_at:
                raise ValueError("เวลาตั้งค่าส่งคำถามไม่ถูกต้อง")
            normalized_scheduled_for = scheduled_at.isoformat()
            if now and scheduled_at > now:
                status = "scheduled"
                activated_at = None

        with self._lock:
            if status == "open":
                self.conn.execute(
                    """
                    UPDATE questions
                    SET status = 'closed', closed_at = COALESCE(closed_at, ?)
                    WHERE room_id = ? AND status = 'open'
                    """,
                    (timestamp, room["id"]),
                )
            self.conn.execute(
                """
                INSERT INTO questions (
                    id,
                    room_id,
                    prompt,
                    points,
                    correct_option_id,
                    tags_text,
                    status,
                    time_limit_seconds,
                    scheduled_for,
                    activated_at,
                    audience_type,
                    target_group,
                    target_student_ids_text,
                    created_at,
                    closed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)
                """,
                (
                    question_id,
                    room["id"],
                    clean_prompt,
                    points,
                    correct_option_id,
                    dump_tags(clean_tags),
                    status,
                    time_limit_seconds,
                    normalized_scheduled_for,
                    activated_at,
                    normalized_audience_type,
                    normalized_target_group,
                    dump_identifier_list(normalized_target_student_ids),
                    timestamp,
                ),
            )
            self.conn.executemany(
                """
                INSERT INTO options (id, question_id, label, text, position)
                VALUES (?, ?, ?, ?, ?)
                """,
                option_rows,
            )
            self.conn.commit()

        return {
            "id": question_id,
            "status": status,
            "tags": clean_tags,
            "scheduled_for": normalized_scheduled_for,
            "audience_type": normalized_audience_type,
            "target_group": normalized_target_group,
            "target_student_ids": normalized_target_student_ids,
            "audience_label": self._question_audience_label(
                {
                    "audience_type": normalized_audience_type,
                    "target_group": normalized_target_group,
                    "target_student_ids_text": dump_identifier_list(normalized_target_student_ids),
                }
            ),
        }

    def activate_due_scheduled_questions(self, room_code: str | None = None) -> list[str]:
        now = utc_now()
        normalized_room = (room_code or "").strip().upper()

        if normalized_room:
            room_rows = self.conn.execute(
                """
                SELECT id, code
                FROM rooms
                WHERE code = ?
                LIMIT 1
                """,
                (normalized_room,),
            ).fetchall()
        else:
            room_rows = self.conn.execute(
                """
                SELECT DISTINCT r.id, r.code
                FROM rooms r
                JOIN questions q ON q.room_id = r.id
                WHERE q.status = 'scheduled'
                  AND q.scheduled_for IS NOT NULL
                  AND q.scheduled_for <= ?
                """,
                (now,),
            ).fetchall()

        if not room_rows:
            return []

        activated_room_codes: list[str] = []
        with self._lock:
            for room in room_rows:
                open_question = self.conn.execute(
                    """
                    SELECT id
                    FROM questions
                    WHERE room_id = ? AND status = 'open'
                    LIMIT 1
                    """,
                    (room["id"],),
                ).fetchone()
                if open_question:
                    continue

                due_question = self.conn.execute(
                    """
                    SELECT id, scheduled_for
                    FROM questions
                    WHERE room_id = ?
                      AND status = 'scheduled'
                      AND scheduled_for IS NOT NULL
                      AND scheduled_for <= ?
                    ORDER BY scheduled_for, created_at
                    LIMIT 1
                    """,
                    (room["id"], now),
                ).fetchone()
                if not due_question:
                    continue

                self.conn.execute(
                    """
                    UPDATE questions
                    SET status = 'open',
                        activated_at = COALESCE(activated_at, ?)
                    WHERE id = ?
                    """,
                    (now, due_question["id"]),
                )
                activated_room_codes.append(room["code"])

            if activated_room_codes:
                self.conn.commit()

        return activated_room_codes

    def submit_answer(
        self,
        room_code: str,
        question_id: str,
        student_id: str,
        option_id: str,
        user_id: str | None = None,
    ) -> dict:
        room = self._room_row(room_code)
        student = self.conn.execute(
            """
            SELECT id, name, user_id, group_label
            FROM students
            WHERE id = ? AND room_id = ?
            LIMIT 1
            """,
            (student_id, room["id"]),
        ).fetchone()
        if not student:
            raise KeyError("student_not_found")
        self._ensure_student_row_access(student, user_id)

        question = self.conn.execute(
            """
            SELECT
                id,
                prompt,
                points,
                correct_option_id,
                status,
                audience_type,
                target_group,
                target_student_ids_text
            FROM questions
            WHERE id = ? AND room_id = ?
            LIMIT 1
            """,
            (question_id, room["id"]),
        ).fetchone()
        if not question:
            raise KeyError("question_not_found")
        if question["status"] != "open":
            raise ValueError("คำถามข้อนี้ถูกปิดไปแล้ว")
        if not self._question_targets_student(question, student):
            raise ValueError("คำถามข้อนี้ไม่ได้ถูกส่งมาถึงนักเรียนคนนี้")

        option = self.conn.execute(
            """
            SELECT id, label, text
            FROM options
            WHERE id = ? AND question_id = ?
            LIMIT 1
            """,
            (option_id, question_id),
        ).fetchone()
        if not option:
            raise ValueError("ไม่พบตัวเลือกคำตอบที่ส่งมา")

        with self._lock:
            existing = self.conn.execute(
                """
                SELECT id
                FROM answers
                WHERE question_id = ? AND student_id = ?
                LIMIT 1
                """,
                (question_id, student_id),
            ).fetchone()
            if existing:
                raise ValueError("นักเรียนคนนี้ตอบคำถามข้อนี้ไปแล้ว")

            is_correct = 1 if option["id"] == question["correct_option_id"] else 0
            score_awarded = question["points"] if is_correct else 0
            answered_at = utc_now()

            self.conn.execute(
                """
                INSERT INTO answers (
                    id,
                    question_id,
                    student_id,
                    option_id,
                    is_correct,
                    score_awarded,
                    answered_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    uuid.uuid4().hex,
                    question_id,
                    student_id,
                    option["id"],
                    is_correct,
                    score_awarded,
                    answered_at,
                ),
            )
            self.conn.commit()

        return {
            "student_id": student["id"],
            "student_name": student["name"],
            "question_id": question["id"],
            "is_correct": bool(is_correct),
            "score_awarded": score_awarded,
            "option_label": option["label"],
        }

    def close_question(self, room_code: str, question_id: str) -> None:
        room = self._room_row(room_code)
        with self._lock:
            question = self.conn.execute(
                """
                SELECT id
                FROM questions
                WHERE id = ? AND room_id = ?
                LIMIT 1
                """,
                (question_id, room["id"]),
            ).fetchone()
            if not question:
                raise KeyError("question_not_found")

            self.conn.execute(
                """
                UPDATE questions
                SET status = 'closed', closed_at = COALESCE(closed_at, ?)
                WHERE id = ? AND room_id = ?
                """,
                (utc_now(), question_id, room["id"]),
            )
            self.conn.commit()

    def close_question_for_teacher(
        self,
        room_code: str,
        question_id: str,
        teacher_user_id: str,
    ) -> None:
        room = self._ensure_teacher_room_access(self._room_row(room_code), teacher_user_id)
        with self._lock:
            question = self.conn.execute(
                """
                SELECT id
                FROM questions
                WHERE id = ? AND room_id = ?
                LIMIT 1
                """,
                (question_id, room["id"]),
            ).fetchone()
            if not question:
                raise KeyError("question_not_found")

            self.conn.execute(
                """
                UPDATE questions
                SET status = 'closed', closed_at = COALESCE(closed_at, ?)
                WHERE id = ? AND room_id = ?
                """,
                (utc_now(), question_id, room["id"]),
            )
            self.conn.commit()

    def get_teacher_state(
        self,
        room_code: str,
        online_student_ids: Iterable[str] | None = None,
        teacher_user_id: str | None = None,
    ) -> dict:
        room = self._room_row(room_code)
        if teacher_user_id:
            room = self._ensure_teacher_room_access(room, teacher_user_id)
        self.activate_due_scheduled_questions(room["code"])
        self._backfill_teacher_student_links(room["id"], room["teacher_user_id"])
        online_lookup = set(online_student_ids or [])

        students = self._scoreboard(room["id"])
        for index, student in enumerate(students, start=1):
            student["rank"] = index
            student["online"] = student["id"] in online_lookup

        question_history = self._question_history(room["id"])
        released_questions = [item for item in question_history if item["has_started"]]
        active_question = self._active_question_row(room["id"])
        latest_question = active_question or self._latest_question_row(room["id"])
        current_question = (
            self._question_detail(room["id"], latest_question) if latest_question else None
        )

        total_students = len(students)
        total_questions = len(released_questions)
        total_answers = sum(item["answer_count"] for item in released_questions)
        total_correct = sum(item["correct_count"] for item in released_questions)
        scores = [student["total_score"] for student in students]
        student_analytics = self._student_analytics(
            room["id"],
            students,
            total_students,
        )
        heatmap = self._performance_heatmap(room["id"], students, released_questions)

        for student in students:
            detail = student_analytics.get(student["id"])
            if not detail:
                continue
            summary = detail["summary"]
            student["participation_rate"] = summary["participation_rate"]
            student["score_rate"] = summary["score_rate"]
            student["avg_response_seconds"] = summary["avg_response_seconds"]
            student["speed_score"] = summary["speed_score"]
            student["ranking_score"] = summary["ranking_score"]

        return {
            "room": {
                "code": room["code"],
                "teacher_label": room["teacher_label"],
                "created_at": room["created_at"],
            },
            "analytics": {
                "total_students": total_students,
                "online_students": sum(1 for student in students if student["online"]),
                "total_questions": total_questions,
                "total_answers": total_answers,
                "accuracy_rate": round((total_correct / total_answers) * 100, 1)
                if total_answers
                else 0.0,
                "linked_student_accounts": self._teacher_linked_student_count(room["teacher_user_id"]),
                "average_score": round(sum(scores) / total_students, 1)
                if total_students
                else 0.0,
                "highest_score": max(scores, default=0),
            },
            "students": students,
            "student_analytics": student_analytics,
            "heatmap": heatmap,
            "current_question": current_question,
            "question_history": question_history,
        }

    def get_student_state(
        self,
        room_code: str,
        student_id: str,
        user_id: str | None = None,
    ) -> dict:
        room = self._room_row(room_code)
        self.activate_due_scheduled_questions(room["code"])
        student = self.conn.execute(
            """
            SELECT id, name, user_id, group_label
            FROM students
            WHERE id = ? AND room_id = ?
            LIMIT 1
            """,
            (student_id, room["id"]),
        ).fetchone()
        if not student:
            raise KeyError("student_not_found")
        self._ensure_student_row_access(student, user_id)
        self._link_teacher_student(room["teacher_user_id"], user_id or student["user_id"], room["id"])

        summary = self._student_summary(room["id"], student_id)
        active_question = self._active_question_row(room["id"])
        active_payload = None

        if active_question and self._question_targets_student(active_question, student):
            active_payload = self._student_active_question(active_question, student_id)

        last_result = self._student_last_result(room["id"], student_id)

        return {
            "room": {
                "code": room["code"],
                "teacher_label": room["teacher_label"],
            },
            "student": summary,
            "active_question": active_payload,
            "last_result": last_result,
            "linked_teachers": self.student_linked_teachers(user_id or student["user_id"]),
        }

    def create_report_csv(self, room_code: str, teacher_user_id: str | None = None) -> str:
        room = self._room_row(room_code)
        if teacher_user_id:
            room = self._ensure_teacher_room_access(room, teacher_user_id)
        scoreboard = {item["id"]: item for item in self._scoreboard(room["id"])}

        rows = self.conn.execute(
            """
            SELECT
                s.id AS student_id,
                s.name AS student_name,
                s.group_label AS student_group_label,
                q.prompt AS question_prompt,
                q.points AS question_points,
                q.status AS question_status,
                q.audience_type AS question_audience_type,
                q.target_group AS question_target_group,
                q.target_student_ids_text AS question_target_student_ids_text,
                q.created_at AS question_created_at,
                chosen.label AS selected_option_label,
                chosen.text AS selected_option_text,
                correct.label AS correct_option_label,
                correct.text AS correct_option_text,
                a.is_correct AS is_correct,
                a.score_awarded AS score_awarded,
                a.answered_at AS answered_at
            FROM students s
            JOIN questions q ON q.room_id = s.room_id
            LEFT JOIN answers a ON a.student_id = s.id AND a.question_id = q.id
            LEFT JOIN options chosen ON chosen.id = a.option_id
            LEFT JOIN options correct ON correct.id = q.correct_option_id
            WHERE s.room_id = ?
            ORDER BY s.name COLLATE NOCASE, q.created_at
            """,
            (room["id"],),
        ).fetchall()

        buffer = io.StringIO(newline="")
        writer = csv.writer(buffer)
        writer.writerow(
            [
                "student_name",
                "student_group",
                "total_score",
                "correct_count",
                "wrong_count",
                "question_prompt",
                "question_points",
                "question_status",
                "question_audience",
                "selected_option_label",
                "selected_option_text",
                "correct_option_label",
                "correct_option_text",
                "is_correct",
                "score_awarded",
                "answered_at",
            ]
        )

        for row in rows:
            if not self._question_targets_student(
                {
                    "audience_type": row["question_audience_type"],
                    "target_group": row["question_target_group"],
                    "target_student_ids_text": row["question_target_student_ids_text"],
                },
                {
                    "id": row["student_id"],
                    "group_label": row["student_group_label"],
                },
            ):
                continue

            summary = scoreboard.get(row["student_id"], {})
            writer.writerow(
                [
                    row["student_name"],
                    normalize_group_label(row["student_group_label"]) or "",
                    summary.get("total_score", 0),
                    summary.get("correct_count", 0),
                    summary.get("wrong_count", 0),
                    row["question_prompt"],
                    row["question_points"],
                    row["question_status"],
                    self._question_audience_label(
                        {
                            "audience_type": row["question_audience_type"],
                            "target_group": row["question_target_group"],
                            "target_student_ids_text": row["question_target_student_ids_text"],
                        }
                    ),
                    row["selected_option_label"] or "",
                    row["selected_option_text"] or "",
                    row["correct_option_label"] or "",
                    row["correct_option_text"] or "",
                    ""
                    if row["is_correct"] is None
                    else ("true" if row["is_correct"] else "false"),
                    row["score_awarded"] if row["score_awarded"] is not None else "",
                    row["answered_at"] or "",
                ]
            )

        return buffer.getvalue()

    def _room_row(self, room_code: str) -> sqlite3.Row:
        normalized = (room_code or "").strip().upper()
        room = self.conn.execute(
            """
            SELECT id, code, teacher_label, created_at, teacher_user_id
            FROM rooms
            WHERE code = ?
            LIMIT 1
            """,
            (normalized,),
        ).fetchone()
        if not room:
            raise KeyError("room_not_found")
        return room

    def _ensure_teacher_room_access(
        self,
        room: sqlite3.Row,
        teacher_user_id: str,
    ) -> sqlite3.Row:
        if not room["teacher_user_id"]:
            with self._lock:
                self.conn.execute(
                    "UPDATE rooms SET teacher_user_id = ? WHERE id = ?",
                    (teacher_user_id, room["id"]),
                )
                self.conn.commit()
            room = self._room_row(room["code"])

        if room["teacher_user_id"] != teacher_user_id:
            raise PermissionError("forbidden_room_access")

        return room

    def _ensure_student_row_access(
        self,
        student_row: sqlite3.Row,
        user_id: str | None,
    ) -> None:
        if not user_id:
            return

        if not student_row["user_id"]:
            with self._lock:
                self.conn.execute(
                    "UPDATE students SET user_id = ? WHERE id = ?",
                    (user_id, student_row["id"]),
                )
                self.conn.commit()
            return

        if student_row["user_id"] != user_id:
            raise PermissionError("forbidden_student_access")

    def _generate_room_code(self) -> str:
        alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
        while True:
            code = "".join(random.choice(alphabet) for _ in range(6))
            exists = self.conn.execute(
                "SELECT 1 FROM rooms WHERE code = ? LIMIT 1",
                (code,),
            ).fetchone()
            if not exists:
                return code

    def _room_students(self, room_id: int) -> list[sqlite3.Row]:
        return self.conn.execute(
            """
            SELECT id, name, user_id, group_label
            FROM students
            WHERE room_id = ?
            ORDER BY name COLLATE NOCASE
            """,
            (room_id,),
        ).fetchall()

    def _question_targets_student(self, question: sqlite3.Row | dict, student: sqlite3.Row | dict) -> bool:
        audience_type = (question["audience_type"] or "all").strip().lower()
        if audience_type == "group":
            return normalize_group_label(question["target_group"]) == normalize_group_label(
                student["group_label"]
            )
        if audience_type == "students":
            target_student_ids = question["target_student_ids"] if "target_student_ids" in question.keys() else load_identifier_list(question["target_student_ids_text"])
            return student["id"] in normalize_identifier_list(target_student_ids)
        return True

    def _question_target_students(
        self,
        room_id: int,
        question: sqlite3.Row | dict,
        students: list[sqlite3.Row] | None = None,
    ) -> list[sqlite3.Row]:
        room_students = students or self._room_students(room_id)
        return [student for student in room_students if self._question_targets_student(question, student)]

    def _question_audience_label(self, question: sqlite3.Row | dict) -> str:
        audience_type = (question["audience_type"] or "all").strip().lower()
        if audience_type == "group":
            target_group = normalize_group_label(question["target_group"]) or "-"
            return f"กลุ่ม {target_group}"
        if audience_type == "students":
            target_student_ids = question["target_student_ids"] if "target_student_ids" in question.keys() else load_identifier_list(question["target_student_ids_text"])
            target_count = len(normalize_identifier_list(target_student_ids))
            return "รายบุคคล" if target_count <= 1 else f"รายบุคคล {target_count} คน"
        return "ทั้งห้อง"

    def _question_audience_payload(self, question: sqlite3.Row | dict) -> dict:
        audience_type = (question["audience_type"] or "all").strip().lower()
        target_group = normalize_group_label(question["target_group"])
        target_student_ids = (
            normalize_identifier_list(question["target_student_ids"])
            if "target_student_ids" in question.keys()
            else load_identifier_list(question["target_student_ids_text"])
        )
        return {
            "audience_type": audience_type,
            "target_group": target_group,
            "target_student_ids": target_student_ids,
            "audience_label": self._question_audience_label(question),
        }

    def _scoreboard(self, room_id: int) -> list[dict]:
        rows = self.conn.execute(
            """
            SELECT
                s.id,
                s.name,
                s.group_label,
                COALESCE(SUM(a.score_awarded), 0) AS total_score,
                COALESCE(SUM(CASE WHEN a.is_correct = 1 THEN 1 ELSE 0 END), 0) AS correct_count,
                COALESCE(SUM(CASE WHEN a.is_correct = 0 THEN 1 ELSE 0 END), 0) AS wrong_count,
                COUNT(a.id) AS answered_count
            FROM students s
            LEFT JOIN answers a ON a.student_id = s.id
            WHERE s.room_id = ?
            GROUP BY s.id
            ORDER BY total_score DESC, correct_count DESC, s.name COLLATE NOCASE
            """,
            (room_id,),
        ).fetchall()

        scoreboard = []
        for row in rows:
            answered_count = row["answered_count"]
            scoreboard.append(
                {
                    "id": row["id"],
                    "name": row["name"],
                    "group_label": normalize_group_label(row["group_label"]),
                    "total_score": row["total_score"],
                    "correct_count": row["correct_count"],
                    "wrong_count": row["wrong_count"],
                    "answered_count": answered_count,
                    "accuracy": round((row["correct_count"] / answered_count) * 100, 1)
                    if answered_count
                    else 0.0,
                }
            )

        return scoreboard

    def _student_summary(self, room_id: int, student_id: str) -> dict:
        row = self.conn.execute(
            """
            SELECT
                s.id,
                s.name,
                s.group_label,
                COALESCE(SUM(a.score_awarded), 0) AS total_score,
                COALESCE(SUM(CASE WHEN a.is_correct = 1 THEN 1 ELSE 0 END), 0) AS correct_count,
                COALESCE(SUM(CASE WHEN a.is_correct = 0 THEN 1 ELSE 0 END), 0) AS wrong_count,
                COUNT(a.id) AS answered_count
            FROM students s
            LEFT JOIN answers a ON a.student_id = s.id
            WHERE s.room_id = ? AND s.id = ?
            GROUP BY s.id
            LIMIT 1
            """,
            (room_id, student_id),
        ).fetchone()

        if not row:
            raise KeyError("student_not_found")

        answered_count = row["answered_count"]
        return {
            "id": row["id"],
            "name": row["name"],
            "group_label": normalize_group_label(row["group_label"]),
            "total_score": row["total_score"],
            "correct_count": row["correct_count"],
            "wrong_count": row["wrong_count"],
            "answered_count": answered_count,
            "accuracy": round((row["correct_count"] / answered_count) * 100, 1)
            if answered_count
            else 0.0,
        }

    def _latest_question_row(self, room_id: int) -> sqlite3.Row | None:
        return self.conn.execute(
            """
            SELECT
                id,
                prompt,
                points,
                correct_option_id,
                tags_text,
                status,
                time_limit_seconds,
                scheduled_for,
                activated_at,
                audience_type,
                target_group,
                target_student_ids_text,
                created_at,
                closed_at
            FROM questions
            WHERE room_id = ?
            ORDER BY COALESCE(scheduled_for, created_at) DESC, created_at DESC
            LIMIT 1
            """,
            (room_id,),
        ).fetchone()

    def _active_question_row(self, room_id: int) -> sqlite3.Row | None:
        return self.conn.execute(
            """
            SELECT
                id,
                prompt,
                points,
                correct_option_id,
                tags_text,
                status,
                time_limit_seconds,
                scheduled_for,
                activated_at,
                audience_type,
                target_group,
                target_student_ids_text,
                created_at,
                closed_at
            FROM questions
            WHERE room_id = ? AND status = 'open'
            ORDER BY created_at DESC
            LIMIT 1
            """,
            (room_id,),
        ).fetchone()

    def _question_history(self, room_id: int) -> list[dict]:
        rows = self.conn.execute(
            """
            SELECT
                q.id,
                q.prompt,
                q.points,
                q.tags_text,
                q.status,
                q.scheduled_for,
                q.activated_at,
                q.audience_type,
                q.target_group,
                q.target_student_ids_text,
                q.created_at,
                q.closed_at,
                COUNT(a.id) AS answer_count,
                COALESCE(SUM(CASE WHEN a.is_correct = 1 THEN 1 ELSE 0 END), 0) AS correct_count,
                correct.label AS correct_option_label,
                correct.text AS correct_option_text
            FROM questions q
            LEFT JOIN answers a ON a.question_id = q.id
            LEFT JOIN options correct ON correct.id = q.correct_option_id
            WHERE q.room_id = ?
            GROUP BY q.id
            ORDER BY COALESCE(q.activated_at, q.scheduled_for, q.created_at) DESC, q.created_at DESC
            """,
            (room_id,),
        ).fetchall()

        history = []
        for row in rows:
            answer_count = row["answer_count"]
            history.append(
                {
                    "id": row["id"],
                    "prompt": row["prompt"],
                    "points": row["points"],
                    "tags": load_tags(row["tags_text"]),
                    "status": row["status"],
                    "scheduled_for": row["scheduled_for"],
                    "activated_at": row["activated_at"],
                    "audience_type": row["audience_type"],
                    "target_group": normalize_group_label(row["target_group"]),
                    "target_student_ids": load_identifier_list(row["target_student_ids_text"]),
                    "audience_label": self._question_audience_label(row),
                    "created_at": row["created_at"],
                    "closed_at": row["closed_at"],
                    "has_started": bool(row["activated_at"]),
                    "answer_count": answer_count,
                    "correct_count": row["correct_count"],
                    "accuracy": round((row["correct_count"] / answer_count) * 100, 1)
                    if answer_count
                    else 0.0,
                    "correct_option_label": row["correct_option_label"],
                    "correct_option_text": row["correct_option_text"],
                }
            )

        return history

    def _question_detail(self, room_id: int, question: sqlite3.Row) -> dict:
        options = self.conn.execute(
            """
            SELECT
                o.id,
                o.label,
                o.text,
                o.position,
                COUNT(a.id) AS answer_count
            FROM options o
            LEFT JOIN answers a ON a.option_id = o.id
            WHERE o.question_id = ?
            GROUP BY o.id
            ORDER BY o.position
            """,
            (question["id"],),
        ).fetchall()

        target_students = self._question_target_students(room_id, question)
        answer_rows = self.conn.execute(
            """
            SELECT
                a.option_id AS option_id,
                a.student_id AS student_id,
                picked.label AS option_label,
                picked.text AS option_text,
                a.is_correct AS is_correct,
                a.score_awarded AS score_awarded,
                a.answered_at AS answered_at
            FROM answers a
            LEFT JOIN options picked ON picked.id = a.option_id
            WHERE a.question_id = ?
            """,
            (question["id"],),
        ).fetchall()
        answer_lookup = {row["student_id"]: row for row in answer_rows}

        if question["status"] == "scheduled" and not question["activated_at"]:
            answered_count = 0
            correct_count = 0
            pending_students = [student["name"] for student in target_students]
            response_payload: list[dict] = []
        else:
            answered_count = sum(1 for answer in answer_lookup.values() if answer["answered_at"])
            correct_count = sum(1 for answer in answer_lookup.values() if answer["is_correct"] == 1)
            pending_students = []
            response_payload = []
            for student in target_students:
                answer = answer_lookup.get(student["id"])
                if not answer or not answer["answered_at"]:
                    pending_students.append(student["name"])
                response_payload.append(
                    {
                        "student_id": student["id"],
                        "student_name": student["name"],
                        "student_group": normalize_group_label(student["group_label"]),
                        "option_id": answer["option_id"] if answer else None,
                        "option_label": answer["option_label"] if answer else None,
                        "option_text": answer["option_text"] if answer else None,
                        "is_correct": None if not answer else bool(answer["is_correct"]),
                        "score_awarded": (answer["score_awarded"] or 0) if answer else 0,
                        "answered_at": answer["answered_at"] if answer else None,
                    }
                )

        option_payload = []
        for option in options:
            answer_count = option["answer_count"]
            option_payload.append(
                {
                    "id": option["id"],
                    "label": option["label"],
                    "text": option["text"],
                    "answer_count": answer_count,
                    "answer_percent": round((answer_count / answered_count) * 100, 1)
                    if answered_count
                    else 0.0,
                    "is_correct": option["id"] == question["correct_option_id"],
                }
            )
        audience_payload = self._question_audience_payload(question)

        return {
            "id": question["id"],
            "prompt": question["prompt"],
            "points": question["points"],
            "tags": load_tags(question["tags_text"]),
            "status": question["status"],
            "time_limit_seconds": question["time_limit_seconds"],
            "scheduled_for": question["scheduled_for"],
            "activated_at": question["activated_at"],
            "created_at": question["created_at"],
            "closed_at": question["closed_at"],
            "answer_count": answered_count,
            "correct_count": correct_count,
            "recipient_count": len(target_students),
            "pending_count": len(pending_students),
            "pending_students": pending_students,
            "options": option_payload,
            "responses": response_payload,
            **audience_payload,
        }

    def _student_active_question(self, question: sqlite3.Row, student_id: str) -> dict:
        options = self.conn.execute(
            """
            SELECT id, label, text
            FROM options
            WHERE question_id = ?
            ORDER BY position
            """,
            (question["id"],),
        ).fetchall()

        my_answer = self.conn.execute(
            """
            SELECT
                a.option_id,
                picked.label AS option_label,
                picked.text AS option_text,
                a.answered_at
            FROM answers a
            JOIN options picked ON picked.id = a.option_id
            WHERE a.question_id = ? AND a.student_id = ?
            LIMIT 1
            """,
            (question["id"], student_id),
        ).fetchone()
        audience_payload = self._question_audience_payload(question)

        return {
            "id": question["id"],
            "prompt": question["prompt"],
            "points": question["points"],
            "tags": load_tags(question["tags_text"]),
            "status": question["status"],
            "time_limit_seconds": question["time_limit_seconds"],
            "scheduled_for": question["scheduled_for"],
            "activated_at": question["activated_at"],
            "created_at": question["created_at"],
            "options": [
                {
                    "id": option["id"],
                    "label": option["label"],
                    "text": option["text"],
                }
                for option in options
            ],
            "submitted": bool(my_answer),
            "selected_option_id": my_answer["option_id"] if my_answer else None,
            "selected_option_label": my_answer["option_label"] if my_answer else None,
            "selected_option_text": my_answer["option_text"] if my_answer else None,
            "answered_at": my_answer["answered_at"] if my_answer else None,
            **audience_payload,
        }

    def _student_last_result(self, room_id: int, student_id: str) -> dict | None:
        row = self.conn.execute(
            """
            SELECT
                q.prompt AS question_prompt,
                q.points AS points,
                q.closed_at AS closed_at,
                a.answered_at AS answered_at,
                a.is_correct AS is_correct,
                a.score_awarded AS score_awarded,
                chosen.label AS selected_option_label,
                chosen.text AS selected_option_text,
                correct.label AS correct_option_label,
                correct.text AS correct_option_text
            FROM answers a
            JOIN questions q ON q.id = a.question_id
            JOIN options chosen ON chosen.id = a.option_id
            JOIN options correct ON correct.id = q.correct_option_id
            WHERE a.student_id = ? AND q.room_id = ? AND q.status = 'closed'
            ORDER BY COALESCE(q.closed_at, q.created_at) DESC
            LIMIT 1
            """,
            (student_id, room_id),
        ).fetchone()

        if not row:
            return None

        return {
            "question_prompt": row["question_prompt"],
            "points": row["points"],
            "closed_at": row["closed_at"],
            "answered_at": row["answered_at"],
            "is_correct": bool(row["is_correct"]),
            "score_awarded": row["score_awarded"],
            "selected_option_label": row["selected_option_label"],
            "selected_option_text": row["selected_option_text"],
            "correct_option_label": row["correct_option_label"],
            "correct_option_text": row["correct_option_text"],
        }

    def _student_analytics(
        self,
        room_id: int,
        students: list[dict],
        total_students: int,
    ) -> dict[str, dict]:
        question_rows = self.conn.execute(
            """
            SELECT
                q.id,
                q.prompt,
                q.points,
                q.tags_text,
                q.status,
                q.scheduled_for,
                q.activated_at,
                q.audience_type,
                q.target_group,
                q.target_student_ids_text,
                q.created_at,
                q.closed_at,
                correct.label AS correct_option_label,
                correct.text AS correct_option_text
            FROM questions q
            JOIN options correct ON correct.id = q.correct_option_id
            WHERE q.room_id = ? AND q.activated_at IS NOT NULL
            ORDER BY COALESCE(q.activated_at, q.created_at) DESC
            """,
            (room_id,),
        ).fetchall()

        answer_rows = self.conn.execute(
            """
            SELECT
                a.student_id,
                a.question_id,
                a.is_correct,
                a.score_awarded,
                a.answered_at,
                q.prompt AS question_prompt,
                q.points AS question_points,
                q.tags_text AS question_tags_text,
                COALESCE(q.activated_at, q.created_at) AS question_started_at,
                q.audience_type AS question_audience_type,
                q.target_group AS question_target_group,
                q.target_student_ids_text AS question_target_student_ids_text,
                chosen.label AS selected_option_label,
                chosen.text AS selected_option_text,
                correct.label AS correct_option_label,
                correct.text AS correct_option_text
            FROM answers a
            JOIN questions q ON q.id = a.question_id
            JOIN options chosen ON chosen.id = a.option_id
            JOIN options correct ON correct.id = q.correct_option_id
            WHERE q.room_id = ?
            ORDER BY a.answered_at DESC
            """,
            (room_id,),
        ).fetchall()

        answer_lookup: dict[str, dict[str, dict]] = {student["id"]: {} for student in students}
        response_times: dict[str, list[float]] = {student["id"]: [] for student in students}

        for row in answer_rows:
            response_seconds = elapsed_seconds(row["question_started_at"], row["answered_at"])
            answer_payload = {
                "question_id": row["question_id"],
                "question_prompt": row["question_prompt"],
                "points": row["question_points"],
                "tags": load_tags(row["question_tags_text"]),
                "answered_at": row["answered_at"],
                "is_correct": bool(row["is_correct"]),
                "score_awarded": row["score_awarded"],
                "response_seconds": round(response_seconds, 1)
                if response_seconds is not None
                else None,
                "selected_option_label": row["selected_option_label"],
                "selected_option_text": row["selected_option_text"],
                "correct_option_label": row["correct_option_label"],
                "correct_option_text": row["correct_option_text"],
            }
            answer_lookup.setdefault(row["student_id"], {})[row["question_id"]] = answer_payload
            if response_seconds is not None:
                response_times.setdefault(row["student_id"], []).append(response_seconds)

        average_response_lookup: dict[str, float | None] = {}
        average_values: list[float] = []
        for student in students:
            student_id = student["id"]
            values = response_times.get(student_id, [])
            if values:
                average_response = round(sum(values) / len(values), 1)
                average_response_lookup[student_id] = average_response
                average_values.append(average_response)
            else:
                average_response_lookup[student_id] = None

        fastest_average = min(average_values) if average_values else None
        slowest_average = max(average_values) if average_values else None
        tag_question_counts: dict[str, int] = {}
        for question in question_rows:
            for tag in load_tags(question["tags_text"]):
                tag_question_counts[tag] = tag_question_counts.get(tag, 0) + 1

        room_tag_axes = [
            tag
            for tag, _ in sorted(
                tag_question_counts.items(),
                key=lambda item: (-item[1], item[0].casefold()),
            )
        ][:6]

        analytics: dict[str, dict] = {}
        for student in students:
            student_id = student["id"]
            target_question_rows = [
                question for question in question_rows if self._question_targets_student(question, student)
            ]
            target_question_count = len(target_question_rows)
            target_available_points = sum(question["points"] for question in target_question_rows)
            answered_count = student["answered_count"]
            participation_rate = (
                round((answered_count / target_question_count) * 100, 1)
                if target_question_count
                else 0.0
            )
            score_rate = (
                round((student["total_score"] / target_available_points) * 100, 1)
                if target_available_points
                else 0.0
            )
            average_response = average_response_lookup.get(student_id)

            if average_response is None:
                speed_score = 0.0
            elif fastest_average is None or slowest_average is None or fastest_average == slowest_average:
                speed_score = 100.0
            else:
                speed_score = round(
                    ((slowest_average - average_response) / (slowest_average - fastest_average)) * 100,
                    1,
                )

            ranking_score = (
                100.0
                if total_students <= 1
                else round(((total_students - student["rank"]) / (total_students - 1)) * 100, 1)
            )

            generic_radar_metrics = [
                {"key": "accuracy", "label": "ความแม่นยำ", "value": student["accuracy"]},
                {"key": "participation", "label": "การมีส่วนร่วม", "value": participation_rate},
                {"key": "mastery", "label": "ผลสัมฤทธิ์", "value": score_rate},
                {"key": "speed", "label": "ความเร็ว", "value": speed_score},
                {"key": "ranking", "label": "อันดับในชั้น", "value": ranking_score},
            ]

            tag_summary: dict[str, dict[str, float]] = {}
            student_tag_set: set[str] = set()
            for question in target_question_rows:
                question_tags = load_tags(question["tags_text"])
                if not question_tags:
                    continue
                student_tag_set.update(question_tags)
                answer = answer_lookup.get(student_id, {}).get(question["id"])
                for tag in question_tags:
                    bucket = tag_summary.setdefault(
                        tag,
                        {"available_points": 0.0, "earned_points": 0.0},
                    )
                    bucket["available_points"] += float(question["points"])
                    if answer:
                        bucket["earned_points"] += float(answer["score_awarded"])

            student_tag_axes = [tag for tag in room_tag_axes if tag in student_tag_set][:6]
            tag_radar_metrics = []
            for tag in student_tag_axes:
                available_points = tag_summary.get(tag, {}).get("available_points", 0.0)
                earned_points = tag_summary.get(tag, {}).get("earned_points", 0.0)
                tag_radar_metrics.append(
                    {
                        "key": f"tag:{tag}",
                        "label": tag,
                        "value": round((earned_points / available_points) * 100, 1)
                        if available_points
                        else 0.0,
                    }
                )

            highlight_metrics = tag_radar_metrics or generic_radar_metrics
            radar_metrics = highlight_metrics if len(highlight_metrics) >= 3 else (
                highlight_metrics + generic_radar_metrics[: max(0, 3 - len(highlight_metrics))]
                if highlight_metrics
                else generic_radar_metrics
            )

            top_strength = max(highlight_metrics, key=lambda item: item["value"], default=None)
            focus_area = min(highlight_metrics, key=lambda item: item["value"], default=None)

            recent_results = []
            for question in target_question_rows[:6]:
                answer = answer_lookup.get(student_id, {}).get(question["id"])
                if answer:
                    recent_results.append(
                        {
                            "question_id": question["id"],
                            "question_prompt": question["prompt"],
                            "points": question["points"],
                            "tags": load_tags(question["tags_text"]),
                            "audience_label": self._question_audience_label(question),
                            "status": "correct" if answer["is_correct"] else "wrong",
                            "answered_at": answer["answered_at"],
                            "response_seconds": answer["response_seconds"],
                            "score_awarded": answer["score_awarded"],
                            "selected_option_label": answer["selected_option_label"],
                            "selected_option_text": answer["selected_option_text"],
                            "correct_option_label": answer["correct_option_label"],
                            "correct_option_text": answer["correct_option_text"],
                        }
                    )
                    continue

                recent_results.append(
                    {
                        "question_id": question["id"],
                        "question_prompt": question["prompt"],
                        "points": question["points"],
                        "tags": load_tags(question["tags_text"]),
                        "audience_label": self._question_audience_label(question),
                        "status": "pending" if question["status"] == "open" else "missed",
                        "answered_at": None,
                        "response_seconds": None,
                        "score_awarded": 0,
                        "selected_option_label": None,
                        "selected_option_text": None,
                        "correct_option_label": question["correct_option_label"],
                        "correct_option_text": question["correct_option_text"],
                    }
                )

            analytics[student_id] = {
                "student_id": student_id,
                "student_name": student["name"],
                "summary": {
                    "rank": student["rank"],
                    "online": student["online"],
                    "group_label": normalize_group_label(student["group_label"]),
                    "total_score": student["total_score"],
                    "correct_count": student["correct_count"],
                    "wrong_count": student["wrong_count"],
                    "answered_count": answered_count,
                    "targeted_question_count": target_question_count,
                    "available_points": target_available_points,
                    "accuracy": student["accuracy"],
                    "participation_rate": participation_rate,
                    "score_rate": score_rate,
                    "avg_response_seconds": average_response,
                    "speed_score": speed_score,
                    "ranking_score": ranking_score,
                },
                "radar_metrics": radar_metrics,
                "top_strength": top_strength,
                "focus_area": focus_area,
                "recent_results": recent_results,
            }

        return analytics

    def _performance_heatmap(
        self,
        room_id: int,
        students: list[dict],
        question_history: list[dict],
    ) -> dict:
        if not students or not question_history:
            return {"questions": [], "rows": []}

        ordered_questions = list(reversed(question_history))
        answer_rows = self.conn.execute(
            """
            SELECT
                a.student_id,
                a.question_id,
                a.is_correct,
                a.score_awarded,
                a.answered_at,
                chosen.label AS selected_option_label,
                chosen.text AS selected_option_text
            FROM answers a
            JOIN questions q ON q.id = a.question_id
            LEFT JOIN options chosen ON chosen.id = a.option_id
            WHERE q.room_id = ?
            """,
            (room_id,),
        ).fetchall()

        answer_lookup: dict[tuple[str, str], sqlite3.Row] = {}
        for row in answer_rows:
            answer_lookup[(row["student_id"], row["question_id"])] = row

        question_columns = []
        for index, question in enumerate(ordered_questions, start=1):
            question_columns.append(
                {
                    "id": question["id"],
                    "label": f"Q{index}",
                    "prompt": question["prompt"],
                    "points": question["points"],
                    "status": question["status"],
                    "audience_label": question["audience_label"],
                    "accuracy": question["accuracy"],
                    "answer_count": question["answer_count"],
                    "correct_count": question["correct_count"],
                    "created_at": question["created_at"],
                }
            )

        value_map = {
            "correct": 100,
            "wrong": 55,
            "pending": 22,
            "missed": 6,
            "not_targeted": 0,
        }

        rows = []
        for student in students:
            cells = []
            for question in ordered_questions:
                if not self._question_targets_student(question, student):
                    cells.append(
                        {
                            "question_id": question["id"],
                            "status": "not_targeted",
                            "value": value_map["not_targeted"],
                            "selected_option_label": None,
                            "selected_option_text": None,
                            "correct_option_label": question["correct_option_label"],
                            "correct_option_text": question["correct_option_text"],
                            "score_awarded": 0,
                            "answered_at": None,
                            "response_seconds": None,
                        }
                    )
                    continue

                answer = answer_lookup.get((student["id"], question["id"]))
                if answer:
                    status = "correct" if answer["is_correct"] else "wrong"
                    question_started_at = question["activated_at"] or question["created_at"]
                    response_seconds = elapsed_seconds(question_started_at, answer["answered_at"])
                    cells.append(
                        {
                            "question_id": question["id"],
                            "status": status,
                            "value": value_map[status],
                            "selected_option_label": answer["selected_option_label"],
                            "selected_option_text": answer["selected_option_text"],
                            "correct_option_label": question["correct_option_label"],
                            "correct_option_text": question["correct_option_text"],
                            "score_awarded": answer["score_awarded"],
                            "answered_at": answer["answered_at"],
                            "response_seconds": round(response_seconds, 1)
                            if response_seconds is not None
                            else None,
                        }
                    )
                    continue

                status = "pending" if question["status"] == "open" else "missed"
                cells.append(
                    {
                        "question_id": question["id"],
                        "status": status,
                        "value": value_map[status],
                        "selected_option_label": None,
                        "selected_option_text": None,
                        "correct_option_label": question["correct_option_label"],
                        "correct_option_text": question["correct_option_text"],
                        "score_awarded": 0,
                        "answered_at": None,
                        "response_seconds": None,
                    }
                )

            rows.append(
                {
                    "student_id": student["id"],
                    "student_name": student["name"],
                    "group_label": normalize_group_label(student["group_label"]),
                    "accuracy": student["accuracy"],
                    "total_score": student["total_score"],
                    "cells": cells,
                }
            )

        return {
            "questions": question_columns,
            "rows": rows,
        }
