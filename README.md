# EduBot AI — Full-stack College Knowledge Assistant

EduBot AI is a Flask application built around the uploaded EduBot college chatbot project. It combines document-grounded Q&A, notice expiry and department/year filtering, English/Tamil/Thanglish responses, browser voice input, per-user chat history, answer reporting, and an admin knowledge dashboard.

## Features

- **RAG document ingestion:** PDF and TXT extraction, approximately 500-character chunks with 80-character overlap, document metadata, SQLite FTS5 retrieval, and a Unicode-aware Python ranking fallback.
- **Grounded answering:** retrieves up to four active chunks. Gemini receives only those snippets plus recent conversation context and is instructed to return `NOT_FOUND` when the snippets do not support an answer. The server appends exact document titles as source citations. Without an API key, the app returns retrieved excerpts instead of inventing an AI answer.
- **Notice validity:** notices can be tagged `All`, `CSE`, `ECE`, `MECH`, `Admissions`, or `Hostel`, with an optional year and expiry date. Expired notices are filtered out before retrieval. Re-uploading a replacement with the same display title, department, and year automatically supersedes the older version.
- **Bilingual support:** English, Tamil script, and Thanglish detection, with an optional user-selected reply language.
- **Voice input:** Web Speech API voice transcription in the browser (`ta-IN` for Tamil selection, `en-IN` otherwise). Browser support and a secure context (HTTPS or localhost) are required.
- **Student experience:** saved conversations, recent conversation context for follow-up questions, quick prompts, citations, and per-answer wrong-answer reporting.
- **Admin knowledge panel:** document upload/delete, Q&A add/edit/delete, flagged-answer review, conversion into verified Q&A overrides, and query/notice/flag/top-topic analytics.
- **Security basics:** Werkzeug password hashing, student/admin role decorators, CSRF validation for every state-changing request, `secure_filename`, extension and PDF signature checks, upload size limits, secure session cookie options, parameterized SQL, security headers, and a per-account chat request limit.

## Project structure

```text
EduBot_AI_FullStack/
├── app.py
├── models.py
├── security.py
├── routes/
│   ├── __init__.py
│   ├── auth.py
│   ├── chat.py
│   └── admin.py
├── services/
│   ├── __init__.py
│   └── rag_service.py
├── templates/
│   ├── base.html
│   ├── index.html
│   ├── login.html
│   ├── chat.html
│   ├── admin.html
│   └── error.html
├── static/
│   ├── js/chat.js
│   └── css/style.css
├── tests/test_app.py
├── instance/
├── uploads/
├── requirements.txt
├── .env.example
└── README.md
```

## Requirements

- Python 3.11 or newer
- SQLite 3 with FTS5 enabled (FTS5 is included in most standard Python SQLite builds; the app falls back to Python matching when FTS5 is unavailable)
- A Google Gemini API key for generated answers. The app uses the Google Gen AI SDK Interactions API (`client.interactions.create()`). It works without a key, but uses source excerpts rather than Gemini generation. See the [Google Gen AI Python SDK documentation](https://googleapis.github.io/python-genai/).
- Internet access in the browser for the requested Tailwind CSS CDN and the pinned `marked.js` / DOMPurify CDN scripts.

## Install and run locally

### 1. Create a virtual environment

```bash
python -m venv .venv

# macOS / Linux
source .venv/bin/activate

# Windows PowerShell
.venv\Scripts\Activate.ps1
```

### 2. Install dependencies

```bash
python -m pip install --upgrade pip
pip install -r requirements.txt
```

### 3. Configure environment

Copy `.env.example` to `.env` and replace the example values.

```bash
# macOS / Linux
cp .env.example .env

# Windows PowerShell
Copy-Item .env.example .env
```

Generate a strong Flask secret key:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Set at least these values in `.env`:

```dotenv
SECRET_KEY=your-generated-long-random-secret
GEMINI_API_KEY=your-gemini-api-key
GEMINI_MODEL=gemini-3.8-flash
ADMIN_EMAIL=admin@your-college.edu
ADMIN_PASSWORD=a-unique-password-with-10-or-more-characters
ADMIN_NAME=EduBot Administrator
ADMIN_CONTACT=College Admission Office
ADMIN_CONTACT_EMAIL=admissions@your-college.edu
ADMIN_CONTACT_PHONE=your-college-office-phone
```

The first admin is created automatically at application startup when `ADMIN_EMAIL` and `ADMIN_PASSWORD` are configured and that email does not already exist. Do not use a public or guessable admin password. If you change the environment password after the admin account has been created, it will not overwrite the stored account password.

Get a Gemini API key from [Google AI Studio](https://aistudio.google.com/app/apikey). `GEMINI_MODEL` is configurable because model availability can vary by Google project and region.

### 4. Start the application

```bash
flask --app app run --debug
```

Open <http://127.0.0.1:5000>.

Students can create an account from **Create account**. The admin uses the configured `ADMIN_EMAIL` and `ADMIN_PASSWORD` at the sign-in page.

### 5. Run the tests

```bash
python -m unittest discover -s tests -v
```

## RAG and notice filtering behaviour

1. An admin uploads a PDF or TXT notice and selects its title, department, optional notice year, and optional `valid_until` date.
2. The app extracts the text, creates overlapping chunks, stores those chunks with their document relationship, and inserts them into FTS5 when available.
3. Chat requests retrieve no more than four chunks. The SQL scope always excludes documents whose `valid_until` date is earlier than today's date. A selected department includes both that department and `All` notices. A selected year includes exact-year notices plus notices with no year tag.
4. Older notices are treated as superseded when a newer upload has the same display title, department, and year. The admin dashboard labels these records as superseded. Reuse the same title to identify a notice family.
5. Verified Q&A overrides are checked before document retrieval. A matching verified override is returned directly and marked as a **Verified College Q&A** source.
6. Otherwise the Gemini prompt contains the question, recent history, and the retrieved document snippets. It explicitly forbids outside facts and instructs the model to return `NOT_FOUND` when the passages do not answer the question.
7. The server appends exact document titles from retrieval as citations. If nothing relevant is retrieved, or Gemini returns `NOT_FOUND`, the answer politely directs the student to the configured college contact.

The chunk splitter is character-based (not a token-count splitter), aiming for 500 characters and 80 characters of overlap. Scanned/image-only PDFs are not OCR'd; upload a text-searchable PDF or a TXT transcription.

## Admin workflows

- **Upload notice:** select PDF/TXT, title, department and optional year/expiry. The document is indexed immediately.
- **Delete notice:** removes the document, stored file, and its searchable chunks.
- **Verified Q&A:** add an approved answer, or edit/delete an existing override. Department-specific entries only apply to that department and `All` entries apply across departments.
- **Flag review:** inspect the student's question, bot answer and note. Enter an approved corrected answer and choose a department, then use **Approve and convert** to create a verified override. You can dismiss reports that do not require a knowledge-base change.
- **Analytics:** query count, active notice count, open report count, and frequent recent question phrases are summarized on the dashboard.

## Production deployment checklist

This is a complete runnable application starter, but a real college deployment still needs institution-specific operational review and configuration:

1. Set a unique, persistent `SECRET_KEY`; use `SESSION_COOKIE_SECURE=true` behind HTTPS.
2. Put the app behind a TLS-terminating reverse proxy and use a production WSGI server, for example:
   ```bash
   gunicorn --workers 2 --bind 0.0.0.0:8000 app:app
   ```
3. Keep `.env`, SQLite files, and uploaded documents outside public/static directories. Persist and back up both the database and `uploads/` directory.
4. Restrict admin account provisioning to trusted staff. Rotate initial credentials, monitor reports, and review uploaded files before publishing them to students.
5. Configure the actual Admission Office contact details, department taxonomy, notice-year policy, per-account chat rate limit, and college timezone (defaults to `Asia/Kolkata`).
6. Check Gemini data handling and the institution's policy before sending document excerpts to an external API. Keep API keys server-side only.
7. Tailwind is loaded from its CDN as requested. For strict production performance or offline deployments, replace the CDN script with a locally compiled, minimized Tailwind stylesheet. The Markdown renderer and sanitizer are pinned to versioned CDN assets; self-host them when required by institutional policy.
8. Web Speech API support differs by browser. It transcribes in the browser; it does not upload raw audio to the Flask backend.
9. SQLite is suitable for a single-host deployment and moderate traffic. For high-concurrency, multi-instance production, migrate persistence to a managed relational database and shared object storage while retaining the same service boundaries.
10. Add college-specific acceptance tests, backup restore tests, accessibility review, monitoring/alerting, and security testing before public launch.

## Notes and limitations

- Retrieval uses lexical FTS5 / token overlap, not vector embeddings. This keeps deployment lightweight and avoids sending complete PDFs to the model. For very large knowledge bases, add a vector index or embedding reranker as a separate retrieval stage.
- Language detection covers Tamil script and common Thanglish indicators; ambiguous romanized Tamil can be detected as English. Students can set the reply language manually.
- The application only uses uploaded and admin-verified college content for official answers. It cannot independently verify whether uploaded notices are authentic or up to date; that is an admin responsibility.
- A correct retrieval source does not guarantee the model will never make a mistake. The report workflow and source titles are provided to support human review.
