"""SQLite schema and query helpers for EduBot AI."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from flask import current_app, g
from werkzeug.security import generate_password_hash


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        db_path = current_app.config["DATABASE"]
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(db_path, timeout=20)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("PRAGMA busy_timeout = 20000")
        g.db = connection
    return g.db


def close_db(_error=None) -> None:
    connection = g.pop("db", None)
    if connection is not None:
        connection.close()


def init_db() -> None:
    db = get_db()
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE COLLATE NOCASE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'student' CHECK(role IN ('student','admin')),
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS documents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            doc_title TEXT NOT NULL,
            stored_filename TEXT NOT NULL UNIQUE,
            original_filename TEXT NOT NULL,
            department TEXT NOT NULL DEFAULT 'All',
            year TEXT,
            valid_until TEXT,
            uploaded_at TEXT NOT NULL,
            uploaded_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            file_sha256 TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS chunks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            doc_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
            chunk_index INTEGER NOT NULL,
            content TEXT NOT NULL,
            UNIQUE(doc_id, chunk_index)
        );

        CREATE TABLE IF NOT EXISTS verified_qa (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            question TEXT NOT NULL,
            answer TEXT NOT NULL,
            department TEXT NOT NULL DEFAULT 'All',
            verified INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS conversations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            title TEXT NOT NULL DEFAULT 'New conversation',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            conversation_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
            role TEXT NOT NULL CHECK(role IN ('user','assistant')),
            content TEXT NOT NULL,
            citations_json TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS flagged_answers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            conversation_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
            message_id INTEGER NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
            question TEXT NOT NULL,
            bot_answer TEXT NOT NULL,
            note TEXT NOT NULL DEFAULT '',
            department TEXT NOT NULL DEFAULT 'All',
            status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open','converted','dismissed')),
            created_at TEXT NOT NULL,
            resolved_at TEXT,
            resolved_faq_id INTEGER REFERENCES verified_qa(id) ON DELETE SET NULL,
            UNIQUE(message_id)
        );

        CREATE INDEX IF NOT EXISTS idx_documents_active ON documents(valid_until, department, year);
        CREATE INDEX IF NOT EXISTS idx_chunks_doc ON chunks(doc_id, chunk_index);
        CREATE INDEX IF NOT EXISTS idx_conversations_user ON conversations(user_id, updated_at DESC);
        CREATE INDEX IF NOT EXISTS idx_messages_conversation ON messages(conversation_id, id);
        CREATE INDEX IF NOT EXISTS idx_messages_role_created_at ON messages(role, created_at);
        CREATE INDEX IF NOT EXISTS idx_flags_status ON flagged_answers(status, created_at DESC);
        """
    )
    # FTS5 is part of standard SQLite builds. If unavailable, the retrieval service
    # falls back to its Unicode-aware Python ranking implementation.
    try:
        db.execute(
            """CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
                chunk_id UNINDEXED, content, doc_title, department,
                tokenize='unicode61 remove_diacritics 2'
            )"""
        )
        db.execute(
            """CREATE VIRTUAL TABLE IF NOT EXISTS qa_fts USING fts5(
                qa_id UNINDEXED, question, answer, department,
                tokenize='unicode61 remove_diacritics 2'
            )"""
        )
    except sqlite3.OperationalError:
        current_app.logger.exception("SQLite FTS5 is unavailable; LIKE/token ranking fallback will be used.")
    db.commit()


def seed_admin(email: str, password: str, name: str = "EduBot Administrator") -> None:
    if not email or not password:
        return
    db = get_db()
    existing = db.execute("SELECT id FROM users WHERE email = ?", (email.strip().lower(),)).fetchone()
    if existing:
        return
    db.execute(
        "INSERT INTO users(name,email,password_hash,role,created_at) VALUES(?,?,?,?,?)",
        (name.strip() or "EduBot Administrator", email.strip().lower(), generate_password_hash(password), "admin", utc_now()),
    )
    db.commit()


def get_user_by_email(email: str):
    return get_db().execute("SELECT * FROM users WHERE email = ? COLLATE NOCASE", (email.strip(),)).fetchone()


def get_user_by_id(user_id: int):
    return get_db().execute("SELECT id,name,email,role,created_at FROM users WHERE id = ?", (user_id,)).fetchone()


def serialize_user(row) -> dict | None:
    if row is None:
        return None
    return {"id": row["id"], "name": row["name"], "email": row["email"], "role": row["role"]}
