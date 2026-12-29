"""EduBot AI application factory.

Run locally with: flask --app app run --debug
"""
from __future__ import annotations

import logging
import os
import secrets
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, flash, redirect, render_template, session, url_for

from models import close_db, init_db, seed_admin
from routes.auth import auth_bp
from routes.chat import chat_bp
from routes.admin import admin_bp
from security import csrf_token, csrf_protect

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__, instance_relative_config=True)
    Path(app.instance_path).mkdir(parents=True, exist_ok=True)

    app.config.from_mapping(
        SECRET_KEY=os.getenv("SECRET_KEY") or secrets.token_hex(32),
        DATABASE=os.getenv("DATABASE_PATH", str(Path(app.instance_path) / "edubot.sqlite3")),
        UPLOAD_FOLDER=os.getenv("UPLOAD_FOLDER", str(BASE_DIR / "uploads")),
        MAX_CONTENT_LENGTH=int(os.getenv("MAX_CONTENT_LENGTH", str(12 * 1024 * 1024))),
        GEMINI_API_KEY=os.getenv("GEMINI_API_KEY", ""),
        GEMINI_MODEL=os.getenv("GEMINI_MODEL", "gemini-3.8-flash"),
        CHAT_RATE_LIMIT_PER_MINUTE=int(os.getenv("CHAT_RATE_LIMIT_PER_MINUTE", "30")),
        COLLEGE_TIMEZONE=os.getenv("COLLEGE_TIMEZONE", "Asia/Kolkata"),
        ADMIN_EMAIL=os.getenv("ADMIN_EMAIL", ""),
        ADMIN_PASSWORD=os.getenv("ADMIN_PASSWORD", ""),
        ADMIN_NAME=os.getenv("ADMIN_NAME", "EduBot Administrator"),
        ADMIN_CONTACT=os.getenv("ADMIN_CONTACT", "College Admission Office"),
        ADMIN_CONTACT_EMAIL=os.getenv("ADMIN_CONTACT_EMAIL", "admissions@example.edu"),
        ADMIN_CONTACT_PHONE=os.getenv("ADMIN_CONTACT_PHONE", "Contact the college office"),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.getenv("SESSION_COOKIE_SECURE", "false").lower() == "true",
        PERMANENT_SESSION_LIFETIME=60 * 60 * 8,
        JSON_SORT_KEYS=False,
    )
    if test_config:
        app.config.update(test_config)

    Path(app.config["UPLOAD_FOLDER"]).mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=getattr(logging, os.getenv("LOG_LEVEL", "INFO").upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    app.register_blueprint(auth_bp)
    app.register_blueprint(chat_bp)
    app.register_blueprint(admin_bp)
    csrf_protect(app)

    app.teardown_appcontext(close_db)

    @app.context_processor
    def inject_globals():
        return {
            "csrf_token": csrf_token,
            "current_user": session.get("user"),
            "admin_contact": app.config["ADMIN_CONTACT"],
        }

    @app.get("/")
    def index():
        if session.get("user"):
            if session["user"].get("role") == "admin":
                return redirect(url_for("admin.dashboard"))
            return redirect(url_for("chat.chat_home"))
        return render_template("index.html")

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "microphone=(self), camera=(), geolocation=()")
        return response

    @app.errorhandler(400)
    def bad_request(error):
        return render_template("error.html", code=400, message="The request could not be processed."), 400

    @app.errorhandler(403)
    def forbidden(error):
        return render_template("error.html", code=403, message="You do not have permission to access this page."), 403

    @app.errorhandler(404)
    def not_found(error):
        return render_template("error.html", code=404, message="The page you requested was not found."), 404

    @app.errorhandler(413)
    def too_large(error):
        return render_template("error.html", code=413, message="The uploaded file is too large. The limit is 12 MB."), 413

    @app.errorhandler(500)
    def internal_error(error):
        app.logger.exception("Unhandled application error: %s", error)
        return render_template("error.html", code=500, message="Something went wrong. Please try again."), 500

    with app.app_context():
        init_db()
        seed_admin(
            app.config.get("ADMIN_EMAIL", ""),
            app.config.get("ADMIN_PASSWORD", ""),
            app.config.get("ADMIN_NAME", "EduBot Administrator"),
        )

    if not os.getenv("SECRET_KEY") and not app.config.get("TESTING"):
        app.logger.warning("SECRET_KEY is not set. Sessions will reset whenever the app restarts.")
    if not app.config.get("GEMINI_API_KEY"):
        app.logger.warning("GEMINI_API_KEY is not set. EduBot will use extractive RAG responses without Gemini.")

    return app


app = create_app()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "5000")), debug=os.getenv("FLASK_DEBUG", "false").lower() == "true")
