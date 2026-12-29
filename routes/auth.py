"""Registration, login, and logout routes."""
from __future__ import annotations

from urllib.parse import urljoin, urlparse

from flask import Blueprint, flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from models import get_db, get_user_by_email, serialize_user, utc_now
from security import csrf_token

auth_bp = Blueprint("auth", __name__)


def _safe_next_url(target: str | None) -> str | None:
    if not target:
        return None
    host_url = urlparse(request.host_url)
    redirect_url = urlparse(urljoin(request.host_url, target))
    if redirect_url.scheme in {"http", "https"} and host_url.netloc == redirect_url.netloc:
        return target
    return None


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if session.get("user"):
        return redirect(url_for("admin.dashboard" if session["user"]["role"] == "admin" else "chat.chat_home"))
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        user = get_user_by_email(email) if email else None
        if not user or not check_password_hash(user["password_hash"], password):
            flash("Email or password is incorrect.", "error")
        else:
            session.clear()
            session["user"] = serialize_user(user)
            session.permanent = True
            csrf_token()
            destination = _safe_next_url(request.args.get("next"))
            if not destination:
                destination = url_for("admin.dashboard" if user["role"] == "admin" else "chat.chat_home")
            return redirect(destination)
    return render_template("login.html", mode="login")


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    if session.get("user"):
        return redirect(url_for("chat.chat_home"))
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirmation = request.form.get("confirm_password", "")
        if len(name) < 2 or len(name) > 80:
            flash("Please enter a name between 2 and 80 characters.", "error")
        elif "@" not in email or len(email) > 254:
            flash("Please enter a valid email address.", "error")
        elif len(password) < 10:
            flash("Use a password with at least 10 characters.", "error")
        elif password != confirmation:
            flash("The passwords do not match.", "error")
        elif get_user_by_email(email):
            flash("An account with that email already exists.", "error")
        else:
            db = get_db()
            db.execute(
                "INSERT INTO users(name,email,password_hash,role,created_at) VALUES(?,?,?,?,?)",
                (name, email, generate_password_hash(password), "student", utc_now()),
            )
            db.commit()
            user = get_user_by_email(email)
            session.clear()
            session["user"] = serialize_user(user)
            session.permanent = True
            csrf_token()
            flash("Your student account is ready. Welcome to EduBot!", "success")
            return redirect(url_for("chat.chat_home"))
    return render_template("login.html", mode="register")


@auth_bp.post("/logout")
def logout():
    session.clear()
    flash("You have been signed out.", "success")
    return redirect(url_for("index"))
