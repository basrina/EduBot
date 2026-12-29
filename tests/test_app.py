"""Smoke and unit tests for EduBot AI."""
from __future__ import annotations

import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from app import create_app
from models import get_db
from services.rag_service import ingest_document, local_today, retrieve_chunks, split_text


class EduBotTestCase(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        base = Path(self.tempdir.name)
        self.app = create_app({
            "TESTING": True,
            "SECRET_KEY": "test-secret-key-with-enough-randomness",
            "DATABASE": str(base / "test.sqlite3"),
            "UPLOAD_FOLDER": str(base / "uploads"),
            "GEMINI_API_KEY": "",
            "ADMIN_EMAIL": "admin@test.example",
            "ADMIN_PASSWORD": "a-safe-test-password",
            "ADMIN_NAME": "Test Admin",
            "ADMIN_CONTACT": "Test Admission Office",
            "ADMIN_CONTACT_EMAIL": "office@test.example",
            "ADMIN_CONTACT_PHONE": "555-0100",
        })
        self.client = self.app.test_client()

    def tearDown(self):
        self.tempdir.cleanup()

    def csrf(self) -> str:
        with self.client.session_transaction() as session:
            token = session.get("csrf_token")
        if not token:
            self.client.get("/")
            with self.client.session_transaction() as session:
                token = session.get("csrf_token")
        return token

    def register_student(self):
        self.client.get("/register")
        token = self.csrf()
        response = self.client.post("/register", data={
            "csrf_token": token,
            "name": "Test Student",
            "email": "student@test.example",
            "password": "student-password-123",
            "confirm_password": "student-password-123",
        }, follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        return token

    def test_chunk_splitter_has_overlap(self):
        text = "one two three four five six seven eight nine ten " * 50
        chunks = split_text(text, chunk_size=250, overlap=40)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(chunk) <= 250 for chunk in chunks))
        self.assertIn(chunks[0][-20:], chunks[1])

    def test_expired_documents_are_excluded(self):
        base = Path(self.tempdir.name)
        file_path = base / "notice.txt"
        file_path.write_text(
            "The laboratory safety induction is held in Room 204 on Friday at 10 AM. " * 8,
            encoding="utf-8",
        )
        with self.app.app_context():
            active_id = ingest_document(
                file_path,
                doc_title="Current Lab Notice",
                original_filename="notice.txt",
                department="CSE",
                year="2026",
                valid_until=(date.fromisoformat(local_today()) + timedelta(days=10)).isoformat(),
            )
            results = retrieve_chunks("laboratory safety induction Room 204", "CSE", "2026")
            self.assertTrue(results)
            self.assertEqual(results[0]["doc_id"], active_id)

            expired_path = base / "old_notice.txt"
            expired_path.write_text(
                "ARCHIVED sports day reporting desk is in Block Z at 8 AM. " * 8,
                encoding="utf-8",
            )
            ingest_document(
                expired_path,
                doc_title="Expired Sports Day Notice",
                original_filename="old_notice.txt",
                department="All",
                valid_until=(date.fromisoformat(local_today()) - timedelta(days=1)).isoformat(),
            )
            expired_results = retrieve_chunks("sports day reporting desk Block Z", "All")
            self.assertEqual(expired_results, [])

    def test_new_notice_version_supersedes_previous_version(self):
        base = Path(self.tempdir.name)
        old_path = base / "old_exam_notice.txt"
        new_path = base / "new_exam_notice.txt"
        old_path.write_text("The CSE practical examination venue is Old Block Room 10. " * 8, encoding="utf-8")
        new_path.write_text("The CSE practical examination venue is New Block Room 22. " * 8, encoding="utf-8")
        with self.app.app_context():
            old_id = ingest_document(
                old_path, doc_title="CSE Practical Exam Notice", original_filename="old_exam_notice.txt",
                department="CSE", year="2026",
            )
            new_id = ingest_document(
                new_path, doc_title="CSE Practical Exam Notice", original_filename="new_exam_notice.txt",
                department="CSE", year="2026",
            )
            results = retrieve_chunks("CSE practical examination venue", "CSE", "2026")
            self.assertTrue(results)
            self.assertEqual({item["doc_id"] for item in results}, {new_id})
            self.assertNotIn(old_id, {item["doc_id"] for item in results})

    def test_student_registration_chat_and_report(self):
        self.register_student()
        response = self.client.post("/api/chat", headers={
            "X-CSRF-Token": self.csrf(),
            "Content-Type": "application/json",
        }, json={"question": "Fee structure enna?", "department": "Admissions", "language": "auto"})
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(data["language"], "Thanglish")
        self.assertTrue(data["conversation_id"])
        self.assertTrue(data["message_id"])

        reported = self.client.post("/api/report", headers={
            "X-CSRF-Token": self.csrf(),
            "Content-Type": "application/json",
        }, json={"message_id": data["message_id"], "note": "Please verify the official amount", "department": "Admissions"})
        self.assertEqual(reported.status_code, 200)
        with self.app.app_context():
            flag = get_db().execute("SELECT * FROM flagged_answers").fetchone()
            self.assertIsNotNone(flag)
            self.assertEqual(flag["question"], "Fee structure enna?")
            self.assertEqual(flag["department"], "Admissions")

    def test_admin_route_requires_admin_role(self):
        self.register_student()
        response = self.client.get("/admin/")
        self.assertEqual(response.status_code, 403)

    def test_csrf_is_required_for_mutations(self):
        self.client.get("/register")
        response = self.client.post("/register", data={
            "name": "No Token",
            "email": "notoken@test.example",
            "password": "student-password-123",
            "confirm_password": "student-password-123",
        })
        self.assertEqual(response.status_code, 400)


if __name__ == "__main__":
    unittest.main()
