"""Student chat UI and JSON API."""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone

from flask import Blueprint, current_app, jsonify, render_template, request, session

from models import get_db, utc_now
from security import login_required
from services.rag_service import (
    DEPARTMENTS,
    detect_language,
    find_verified_qa,
    generate_grounded_answer,
    retrieve_chunks,
)

chat_bp = Blueprint("chat", __name__)


def _owned_conversation(conversation_id: int, user_id: int):
    return get_db().execute(
        "SELECT * FROM conversations WHERE id=? AND user_id=?", (conversation_id, user_id)
    ).fetchone()


def _new_conversation(user_id: int, title: str):
    db = get_db()
    now = utc_now()
    cursor = db.execute(
        "INSERT INTO conversations(user_id,title,created_at,updated_at) VALUES(?,?,?,?)",
        (user_id, (title[:60] or "New conversation"), now, now),
    )
    db.commit()
    return int(cursor.lastrowid)


def _serialize_message(row):
    item = dict(row)
    try:
        item["citations"] = json.loads(item.pop("citations_json", "[]"))
    except (TypeError, json.JSONDecodeError):
        item["citations"] = []
    return item


@chat_bp.get("/chat")
@login_required
def chat_home():
    user = session["user"]
    db = get_db()
    conversations = db.execute(
        "SELECT id,title,created_at,updated_at FROM conversations WHERE user_id=? ORDER BY updated_at DESC LIMIT 30",
        (user["id"],),
    ).fetchall()
    selected_id = request.args.get("conversation", type=int)
    current = _owned_conversation(selected_id, user["id"]) if selected_id else None
    messages = []
    if current:
        rows = db.execute(
            "SELECT * FROM messages WHERE conversation_id=? ORDER BY id ASC", (current["id"],)
        ).fetchall()
        messages = [_serialize_message(row) for row in rows]
    return render_template(
        "chat.html",
        conversations=conversations,
        current_conversation=current,
        messages=messages,
        departments=sorted(DEPARTMENTS),
    )


@chat_bp.post("/api/chat")
@login_required
def api_chat():
    payload = request.get_json(silent=True) or {}
    question = str(payload.get("question", "")).strip()
    if not question:
        return jsonify({"error": "Please enter a question."}), 400
    if len(question) > 2000:
        return jsonify({"error": "Questions must be 2,000 characters or fewer."}), 400

    user = session["user"]
    db = get_db()
    rate_limit = int(current_app.config.get("CHAT_RATE_LIMIT_PER_MINUTE", 30))
    since = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(timespec="microseconds")
    recent_count = db.execute(
        """SELECT COUNT(*) AS n FROM messages m JOIN conversations c ON c.id=m.conversation_id
           WHERE c.user_id=? AND m.role='user' AND m.created_at>=?""",
        (user["id"], since),
    ).fetchone()["n"]
    if recent_count >= rate_limit:
        return jsonify({"error": "You have reached the chat limit for this minute. Please try again shortly."}), 429

    conversation_id = payload.get("conversation_id")
    conversation = None
    if conversation_id:
        try:
            conversation = _owned_conversation(int(conversation_id), user["id"])
        except (TypeError, ValueError):
            conversation = None
        if not conversation:
            return jsonify({"error": "Conversation not found."}), 404
    else:
        conversation_id = _new_conversation(user["id"], question)
        conversation = _owned_conversation(conversation_id, user["id"])

    department = str(payload.get("department", "All"))
    if department not in DEPARTMENTS:
        department = "All"
    year = str(payload.get("year", "")).strip()[:20] or None
    requested_language = str(payload.get("language", "auto"))
    language = detect_language(question, requested_language if requested_language in {"English", "Tamil", "Thanglish"} else "auto")

    previous = db.execute(
        "SELECT role,content FROM messages WHERE conversation_id=? ORDER BY id DESC LIMIT 8",
        (conversation_id,),
    ).fetchall()
    history = [{"role": row["role"], "content": row["content"]} for row in reversed(previous)]

    # Follow-up phrases often omit the subject. Include the most recent student question
    # for retrieval in those cases while preserving the literal question for Gemini.
    retrieval_query = question
    follow_up = re.search(r"\b(what about|how about|and |also|அது|அதுக்கு|அதற்கு|அப்போ|இதுக்கு|அதுல)\b", question.lower())
    prior_student_questions = [item["content"] for item in history if item["role"] == "user"]
    if follow_up and prior_student_questions:
        retrieval_query = prior_student_questions[-1] + " " + question

    user_cursor = db.execute(
        "INSERT INTO messages(conversation_id,role,content,citations_json,created_at) VALUES(?,?,?,?,?)",
        (conversation_id, "user", question, "[]", utc_now()),
    )
    user_message_id = int(user_cursor.lastrowid)
    db.commit()

    override = find_verified_qa(retrieval_query, department)
    citations = []
    if override:
        answer = override["answer"]
        citations = [{"title": f"Verified Q&A: {override['question']}", "department": override["department"], "type": "verified_qa"}]
    else:
        chunks = retrieve_chunks(retrieval_query, department, year, top_k=4)
        answer = generate_grounded_answer(question, chunks, history=history, language=language)
        seen = set()
        for chunk in chunks:
            title = chunk["doc_title"]
            if title not in seen:
                seen.add(title)
                citations.append({
                    "title": title,
                    "department": chunk["department"],
                    "year": chunk.get("year"),
                    "valid_until": chunk.get("valid_until"),
                    "type": "document",
                })
        if not citations:
            citations = [{"title": "College Admission Office", "department": "All", "type": "contact"}]

    assistant_cursor = db.execute(
        "INSERT INTO messages(conversation_id,role,content,citations_json,created_at) VALUES(?,?,?,?,?)",
        (conversation_id, "assistant", answer, json.dumps(citations, ensure_ascii=False), utc_now()),
    )
    assistant_message_id = int(assistant_cursor.lastrowid)
    db.execute(
        "UPDATE conversations SET updated_at=?, title=CASE WHEN title='New conversation' THEN ? ELSE title END WHERE id=?",
        (utc_now(), question[:60], conversation_id),
    )
    db.commit()

    return jsonify({
        "conversation_id": conversation_id,
        "department": department,
        "user_message_id": user_message_id,
        "message_id": assistant_message_id,
        "answer": answer,
        "citations": citations,
        "language": language,
        "created_at": utc_now(),
    })


@chat_bp.post("/api/report")
@login_required
def report_answer():
    payload = request.get_json(silent=True) or {}
    raw_message_id = payload.get("message_id")
    try:
        message_id = int(raw_message_id)
    except (TypeError, ValueError):
        return jsonify({"error": "The answer reference is invalid."}), 400
    note = str(payload.get("note", "")).strip()[:1000]
    department = str(payload.get("department", "All"))
    if department not in DEPARTMENTS:
        department = "All"
    if message_id <= 0:
        return jsonify({"error": "The answer reference is invalid."}), 400
    db = get_db()
    message = db.execute(
        """SELECT m.*, c.user_id, c.id AS conversation_id FROM messages m
           JOIN conversations c ON c.id=m.conversation_id
           WHERE m.id=? AND c.user_id=? AND m.role='assistant'""",
        (message_id, session["user"]["id"]),
    ).fetchone()
    if not message:
        return jsonify({"error": "Answer not found."}), 404
    question = db.execute(
        "SELECT content FROM messages WHERE conversation_id=? AND role='user' AND id<? ORDER BY id DESC LIMIT 1",
        (message["conversation_id"], message_id),
    ).fetchone()
    if not question:
        return jsonify({"error": "The original question could not be found."}), 400
    try:
        db.execute(
            """INSERT INTO flagged_answers(user_id,conversation_id,message_id,question,bot_answer,note,department,status,created_at)
               VALUES(?,?,?,?,?,?,?,'open',?)""",
            (session["user"]["id"], message["conversation_id"], message_id, question["content"], message["content"], note, department, utc_now()),
        )
        db.commit()
    except sqlite3.IntegrityError:
        return jsonify({"ok": True, "message": "This answer has already been reported."})
    return jsonify({"ok": True, "message": "Thank you. The admin team will review this answer."})
