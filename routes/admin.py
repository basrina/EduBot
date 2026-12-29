"""Admin knowledge management, review, and analytics routes."""
from __future__ import annotations

import os
import sqlite3
import uuid
from collections import Counter
from pathlib import Path

from flask import Blueprint, current_app, flash, redirect, render_template, request, session, url_for
from werkzeug.utils import secure_filename

from models import get_db, utc_now
from security import admin_required
from services.rag_service import DEPARTMENTS, ingest_document, local_today

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")
ALLOWED_EXTENSIONS = {"pdf", "txt"}


def _allowed_file(filename: str) -> bool:
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def _refresh_qa_index(qa_id: int, question: str, answer: str, department: str) -> None:
    db = get_db()
    try:
        db.execute("DELETE FROM qa_fts WHERE qa_id=?", (str(qa_id),))
        db.execute(
            "INSERT INTO qa_fts(qa_id,question,answer,department) VALUES(?,?,?,?)",
            (str(qa_id), question, answer, department),
        )
    except sqlite3.OperationalError:
        pass


@admin_bp.get("/")
@admin_required
def dashboard():
    db = get_db()
    documents = db.execute(
        """SELECT d.*,
                  (SELECT COUNT(*) FROM chunks c WHERE c.doc_id=d.id) AS chunk_count,
                  EXISTS(SELECT 1 FROM documents newer WHERE newer.doc_title=d.doc_title COLLATE NOCASE
                         AND newer.department=d.department AND newer.year IS d.year
                         AND newer.uploaded_at>d.uploaded_at) AS is_superseded
           FROM documents d ORDER BY d.uploaded_at DESC"""
    ).fetchall()
    faqs = db.execute("SELECT * FROM verified_qa ORDER BY updated_at DESC").fetchall()
    flags = db.execute(
        """SELECT f.*,u.name AS student_name,u.email AS student_email
           FROM flagged_answers f JOIN users u ON u.id=f.user_id
           WHERE f.status='open' ORDER BY f.created_at DESC"""
    ).fetchall()
    total_queries = db.execute("SELECT COUNT(*) AS n FROM messages WHERE role='user'").fetchone()["n"]
    active_notices = db.execute(
        """SELECT COUNT(*) AS n FROM documents d
           WHERE (d.valid_until IS NULL OR d.valid_until >= ?)
           AND NOT EXISTS(SELECT 1 FROM documents newer WHERE newer.doc_title=d.doc_title COLLATE NOCASE
                          AND newer.department=d.department AND newer.year IS d.year
                          AND newer.uploaded_at>d.uploaded_at)""",
        (local_today(),),
    ).fetchone()["n"]
    open_flags = db.execute("SELECT COUNT(*) AS n FROM flagged_answers WHERE status='open'").fetchone()["n"]
    questions = db.execute(
        "SELECT content FROM messages WHERE role='user' ORDER BY id DESC LIMIT 500"
    ).fetchall()
    topics = Counter(" ".join((row["content"].split()[:5])) for row in questions if row["content"].strip())
    top_topics = [{"topic": topic[:70], "count": count} for topic, count in topics.most_common(5)]
    return render_template(
        "admin.html", documents=documents, faqs=faqs, flags=flags,
        metrics={"queries": total_queries, "active_notices": active_notices, "flagged": open_flags},
        top_topics=top_topics, departments=sorted(DEPARTMENTS), current_date=local_today(),
    )


@admin_bp.post("/upload")
@admin_required
def upload_document():
    file = request.files.get("document")
    if not file or not file.filename:
        flash("Choose a PDF or TXT file to upload.", "error")
        return redirect(url_for("admin.dashboard"))
    original = file.filename
    if not _allowed_file(original):
        flash("Only PDF and TXT documents are accepted.", "error")
        return redirect(url_for("admin.dashboard"))
    extension = original.rsplit(".", 1)[1].lower()
    safe_stem = secure_filename(original.rsplit(".", 1)[0]) or "college_notice"
    safe_name = f"{safe_stem}.{extension}"
    file.stream.seek(0)
    if extension == "pdf":
        signature = file.stream.read(5)
        if not signature.startswith(b"%PDF-"):
            flash("The uploaded file does not appear to be a valid PDF.", "error")
            return redirect(url_for("admin.dashboard"))
    elif extension == "txt":
        if b"\x00" in file.stream.read():
            flash("Binary files cannot be uploaded as TXT.", "error")
            return redirect(url_for("admin.dashboard"))
    file.stream.seek(0)

    department = request.form.get("department", "All")
    if department not in DEPARTMENTS:
        flash("Select a valid department tag.", "error")
        return redirect(url_for("admin.dashboard"))
    year = request.form.get("year", "").strip()[:20] or None
    valid_until = request.form.get("valid_until", "").strip() or None
    title = request.form.get("doc_title", "").strip() or Path(safe_name).stem
    if len(title) > 180:
        flash("Document titles must be 180 characters or fewer.", "error")
        return redirect(url_for("admin.dashboard"))

    target_dir = Path(current_app.config["UPLOAD_FOLDER"])
    target_dir.mkdir(parents=True, exist_ok=True)
    stored_name = f"{uuid.uuid4().hex}_{safe_name}"
    target_path = target_dir / stored_name
    try:
        file.save(target_path)
        document_id = ingest_document(
            target_path, doc_title=title, original_filename=original,
            department=department, year=year, valid_until=valid_until,
            uploaded_by=session["user"]["id"],
        )
        # Persist the unique stored name used in the upload directory.
        flash(f"'{title}' uploaded and indexed successfully (document #{document_id}).", "success")
    except Exception as exc:
        current_app.logger.exception("Document upload/indexing failed")
        try:
            target_path.unlink(missing_ok=True)
        except OSError:
            pass
        flash(f"Could not index this document: {exc}", "error")
    return redirect(url_for("admin.dashboard"))


@admin_bp.post("/document/<int:doc_id>/delete")
@admin_required
def delete_document(doc_id: int):
    db = get_db()
    doc = db.execute("SELECT stored_filename FROM documents WHERE id=?", (doc_id,)).fetchone()
    if not doc:
        flash("Document not found.", "error")
        return redirect(url_for("admin.dashboard"))
    chunk_ids = db.execute("SELECT id FROM chunks WHERE doc_id=?", (doc_id,)).fetchall()
    for chunk in chunk_ids:
        try:
            db.execute("DELETE FROM chunks_fts WHERE chunk_id=?", (str(chunk["id"]),))
        except sqlite3.OperationalError:
            pass
    db.execute("DELETE FROM documents WHERE id=?", (doc_id,))
    db.commit()
    stored_path = Path(current_app.config["UPLOAD_FOLDER"]) / doc["stored_filename"]
    try:
        stored_path.unlink(missing_ok=True)
    except OSError:
        current_app.logger.warning("Could not remove uploaded file %s", stored_path)
    flash("Document and its indexed chunks were deleted.", "success")
    return redirect(url_for("admin.dashboard"))


@admin_bp.post("/qa")
@admin_required
def add_qa():
    question = request.form.get("question", "").strip()
    answer = request.form.get("answer", "").strip()
    department = request.form.get("department", "All")
    if not question or not answer or len(question) > 1000 or len(answer) > 5000:
        flash("Enter a question and answer within the allowed lengths.", "error")
    elif department not in DEPARTMENTS:
        flash("Select a valid department tag.", "error")
    else:
        now = utc_now()
        db = get_db()
        cur = db.execute(
            "INSERT INTO verified_qa(question,answer,department,verified,created_at,updated_at) VALUES(?,?,?,1,?,?)",
            (question, answer, department, now, now),
        )
        _refresh_qa_index(int(cur.lastrowid), question, answer, department)
        db.commit()
        flash("Verified Q&A added successfully.", "success")
    return redirect(url_for("admin.dashboard"))


@admin_bp.post("/qa/<int:qa_id>/edit")
@admin_required
def edit_qa(qa_id: int):
    question = request.form.get("question", "").strip()
    answer = request.form.get("answer", "").strip()
    department = request.form.get("department", "All")
    if not question or not answer or len(question) > 1000 or len(answer) > 5000 or department not in DEPARTMENTS:
        flash("The Q&A entry is invalid.", "error")
        return redirect(url_for("admin.dashboard"))
    db = get_db()
    cur = db.execute(
        "UPDATE verified_qa SET question=?,answer=?,department=?,updated_at=? WHERE id=?",
        (question, answer, department, utc_now(), qa_id),
    )
    if cur.rowcount:
        _refresh_qa_index(qa_id, question, answer, department)
        db.commit()
        flash("Verified Q&A updated.", "success")
    else:
        flash("Q&A entry not found.", "error")
    return redirect(url_for("admin.dashboard"))


@admin_bp.post("/qa/<int:qa_id>/delete")
@admin_required
def delete_qa(qa_id: int):
    db = get_db()
    db.execute("DELETE FROM verified_qa WHERE id=?", (qa_id,))
    try:
        db.execute("DELETE FROM qa_fts WHERE qa_id=?", (str(qa_id),))
    except sqlite3.OperationalError:
        pass
    db.commit()
    flash("Verified Q&A removed.", "success")
    return redirect(url_for("admin.dashboard"))


@admin_bp.post("/flags/<int:flag_id>/convert")
@admin_required
def convert_flag(flag_id: int):
    corrected_answer = request.form.get("answer", "").strip()
    department = request.form.get("department", "All")
    if not corrected_answer or len(corrected_answer) > 5000 or department not in DEPARTMENTS:
        flash("Add a corrected answer and valid department before converting.", "error")
        return redirect(url_for("admin.dashboard"))
    db = get_db()
    flag = db.execute("SELECT * FROM flagged_answers WHERE id=? AND status='open'", (flag_id,)).fetchone()
    if not flag:
        flash("This report has already been reviewed.", "error")
        return redirect(url_for("admin.dashboard"))
    now = utc_now()
    cur = db.execute(
        "INSERT INTO verified_qa(question,answer,department,verified,created_at,updated_at) VALUES(?,?,?,1,?,?)",
        (flag["question"], corrected_answer, department, now, now),
    )
    qa_id = int(cur.lastrowid)
    _refresh_qa_index(qa_id, flag["question"], corrected_answer, department)
    db.execute(
        "UPDATE flagged_answers SET status='converted',resolved_at=?,resolved_faq_id=?,department=? WHERE id=?",
        (now, qa_id, department, flag_id),
    )
    db.commit()
    flash("Report converted into a verified Q&A override.", "success")
    return redirect(url_for("admin.dashboard"))


@admin_bp.post("/flags/<int:flag_id>/dismiss")
@admin_required
def dismiss_flag(flag_id: int):
    db = get_db()
    db.execute(
        "UPDATE flagged_answers SET status='dismissed',resolved_at=? WHERE id=? AND status='open'",
        (utc_now(), flag_id),
    )
    db.commit()
    flash("Report dismissed.", "success")
    return redirect(url_for("admin.dashboard"))
