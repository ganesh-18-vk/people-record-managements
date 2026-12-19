import os
import uuid
import csv
import io
from datetime import datetime, date
from functools import wraps

from flask import Flask, render_template, request, redirect, url_for, flash, send_file, abort
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, logout_user, login_required, current_user
from flask_wtf.csrf import CSRFProtect
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import or_

db = SQLAlchemy()
login_manager = LoginManager()
csrf = CSRFProtect()

ALLOWED_EXTENSIONS = {"pdf", "png", "jpg", "jpeg"}
MAX_FILE_SIZE = 20 * 1024 * 1024

class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    is_admin = db.Column(db.Boolean, default=False, nullable=False)
    active = db.Column(db.Boolean, default=True, nullable=False)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

class Person(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(160), nullable=False, index=True)
    phone = db.Column(db.String(25), nullable=False, index=True)
    aadhaar_encrypted = db.Column(db.Text, nullable=True)
    aadhaar_last4 = db.Column(db.String(4), nullable=True)
    address = db.Column(db.Text, nullable=True)
    date_of_birth = db.Column(db.Date, nullable=True)
    notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    created_by_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    documents = db.relationship("Document", backref="person", cascade="all, delete-orphan", lazy=True)

class Document(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    person_id = db.Column(db.Integer, db.ForeignKey("person.id"), nullable=False)
    original_name = db.Column(db.String(255), nullable=False)
    stored_name = db.Column(db.String(255), unique=True, nullable=False)
    uploaded_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

def get_fernet():
    key = os.environ.get("FERNET_KEY", "").strip()
    if not key:
        raise RuntimeError("FERNET_KEY is missing. Follow the README setup instructions.")
    return Fernet(key.encode())

def encrypt_aadhaar(value):
    value = (value or "").replace(" ", "").replace("-", "")
    if not value:
        return None, None
    if not (value.isdigit() and len(value) == 12):
        raise ValueError("Aadhaar number must contain exactly 12 digits.")
    return get_fernet().encrypt(value.encode()).decode(), value[-4:]

def decrypt_aadhaar(value):
    if not value:
        return ""
    try:
        return get_fernet().decrypt(value.encode()).decode()
    except (InvalidToken, ValueError):
        return "Unavailable (encryption key mismatch)"

def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS

def create_app():
    app = Flask(__name__)
    app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "change-this-before-deployment")
    app.config["SQLALCHEMY_DATABASE_URI"] = os.environ.get(
        "DATABASE_URL", "sqlite:///people_records.db"
    )
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    app.config["MAX_CONTENT_LENGTH"] = MAX_FILE_SIZE
    app.config["UPLOAD_FOLDER"] = os.environ.get("UPLOAD_FOLDER", "/app/uploads")

    db.init_app(app)
    login_manager.init_app(app)
    csrf.init_app(app)
    login_manager.login_view = "login"
    login_manager.login_message = "Please sign in to continue."

    @login_manager.user_loader
    def load_user(user_id):
        return db.session.get(User, int(user_id))

    @app.errorhandler(413)
    def too_large(_):
        flash("File is too large. Maximum size is 20 MB.", "error")
        return redirect(request.referrer or url_for("index"))

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if current_user.is_authenticated:
            return redirect(url_for("index"))
        if request.method == "POST":
            user = User.query.filter_by(username=request.form.get("username", "").strip()).first()
            if user and user.active and user.check_password(request.form.get("password", "")):
                login_user(user)
                return redirect(request.args.get("next") or url_for("index"))
            flash("Incorrect username or password.", "error")
        return render_template("login.html")

    @app.post("/logout")
    @login_required
    def logout():
        logout_user()
        return redirect(url_for("login"))

    @app.route("/")
    @login_required
    def index():
        total = Person.query.count()
        docs = Document.query.count()
        q = request.args.get("q", "").strip()
        query = Person.query
        if q:
            query = query.filter(or_(
                Person.name.ilike(f"%{q}%"),
                Person.phone.ilike(f"%{q}%"),
                Person.aadhaar_last4.ilike(f"%{q}%")
            ))
        people = query.order_by(Person.created_at.desc()).limit(500).all()
        return render_template("index.html", people=people, total=total, docs=docs, q=q)

    @app.route("/people/new", methods=["GET", "POST"])
    @login_required
    def new_person():
        if request.method == "POST":
            try:
                name = request.form.get("name", "").strip()
                phone = request.form.get("phone", "").strip()
                if not name or not phone:
                    raise ValueError("Name and phone number are required.")
                encrypted, last4 = encrypt_aadhaar(request.form.get("aadhaar", ""))
                dob_raw = request.form.get("date_of_birth", "").strip()
                dob = date.fromisoformat(dob_raw) if dob_raw else None
                person = Person(
                    name=name, phone=phone, aadhaar_encrypted=encrypted,
                    aadhaar_last4=last4, address=request.form.get("address", "").strip(),
                    date_of_birth=dob, notes=request.form.get("notes", "").strip(),
                    created_by_id=current_user.id
                )
                db.session.add(person)
                db.session.flush()
                save_uploads(person)
                db.session.commit()
                flash("Record saved successfully.", "success")
                return redirect(url_for("person_detail", person_id=person.id))
            except ValueError as exc:
                db.session.rollback()
                flash(str(exc), "error")
            except Exception:
                db.session.rollback()
                app.logger.exception("Could not save record")
                flash("Could not save the record. Check the file type and try again.", "error")
        return render_template("person_form.html", person=None, aadhaar="")

    @app.route("/people/<int:person_id>")
    @login_required
    def person_detail(person_id):
        person = db.get_or_404(Person, person_id)
        return render_template("detail.html", person=person, aadhaar=decrypt_aadhaar(person.aadhaar_encrypted))

    @app.route("/people/<int:person_id>/edit", methods=["GET", "POST"])
    @login_required
    def edit_person(person_id):
        person = db.get_or_404(Person, person_id)
        if request.method == "POST":
            try:
                name = request.form.get("name", "").strip()
                phone = request.form.get("phone", "").strip()
                if not name or not phone:
                    raise ValueError("Name and phone number are required.")
                aadhaar_input = request.form.get("aadhaar", "").strip()
                if aadhaar_input:
                    person.aadhaar_encrypted, person.aadhaar_last4 = encrypt_aadhaar(aadhaar_input)
                dob_raw = request.form.get("date_of_birth", "").strip()
                person.name = name
                person.phone = phone
                person.address = request.form.get("address", "").strip()
                person.date_of_birth = date.fromisoformat(dob_raw) if dob_raw else None
                person.notes = request.form.get("notes", "").strip()
                save_uploads(person)
                db.session.commit()
                flash("Record updated.", "success")
                return redirect(url_for("person_detail", person_id=person.id))
            except ValueError as exc:
                db.session.rollback()
                flash(str(exc), "error")
            except Exception:
                db.session.rollback()
                app.logger.exception("Could not update record")
                flash("Could not update the record. Check the file type and try again.", "error")
        return render_template("person_form.html", person=person, aadhaar="")

    def save_uploads(person):
        os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
        for file in request.files.getlist("documents"):
            if not file or not file.filename:
                continue
            original = secure_filename(file.filename)
            if not allowed_file(original):
                raise ValueError("Only PDF, PNG, JPG and JPEG files are allowed.")
            stored = f"{uuid.uuid4().hex}_{original}"
            file.save(os.path.join(app.config["UPLOAD_FOLDER"], stored))
            db.session.add(Document(person_id=person.id, original_name=original, stored_name=stored))

    @app.get("/documents/<int:document_id>")
    @login_required
    def download_document(document_id):
        document = db.get_or_404(Document, document_id)
        path = os.path.join(app.config["UPLOAD_FOLDER"], document.stored_name)
        if not os.path.isfile(path):
            abort(404)
        return send_file(path, as_attachment=True, download_name=document.original_name)

    @app.post("/people/<int:person_id>/delete")
    @login_required
    def delete_person(person_id):
        person = db.get_or_404(Person, person_id)
        for doc in person.documents:
            path = os.path.join(app.config["UPLOAD_FOLDER"], doc.stored_name)
            if os.path.isfile(path):
                os.remove(path)
        db.session.delete(person)
        db.session.commit()
        flash("Record deleted.", "success")
        return redirect(url_for("index"))

    @app.get("/export.csv")
    @login_required
    def export_csv():
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(["Record ID", "Name", "Phone", "Aadhaar (last 4 digits only)", "Date of birth", "Address", "Created"])
        for p in Person.query.order_by(Person.id).all():
            writer.writerow([p.id, p.name, p.phone, p.aadhaar_last4 or "", p.date_of_birth or "", p.address or "", p.created_at])
        mem = io.BytesIO(output.getvalue().encode("utf-8-sig"))
        mem.seek(0)
        return send_file(mem, mimetype="text/csv", as_attachment=True, download_name="people_records.csv")

    @app.cli.command("init-db")
    def init_db():
        db.create_all()
        print("Database tables are ready.")

    @app.cli.command("create-user")
    def create_user():
        import getpass
        username = input("Username: ").strip()
        if not username or User.query.filter_by(username=username).first():
            print("Username is blank or already exists.")
            return
        password = getpass.getpass("Password (minimum 12 characters): ")
        if len(password) < 12:
            print("Password must be at least 12 characters.")
            return
        admin = input("Make this user an administrator? (y/N): ").strip().lower() == "y"
        user = User(username=username, is_admin=admin)
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        print(f"User '{username}' created.")

    with app.app_context():
        db.create_all()

    return app

app = create_app()
