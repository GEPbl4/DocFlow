from __future__ import annotations

import sqlite3
import shutil
from datetime import datetime
from pathlib import Path

from flask import Flask, flash, redirect, render_template, request, url_for
from sqlalchemy import event, text
from sqlalchemy.engine import Engine
from werkzeug.exceptions import RequestEntityTooLarge

from .config import BACKUP_DIR, BUNDLE_DIR, Config, INSTANCE_DIR, STATIC_DIR, TEMPLATES_DIR, UPLOAD_DIR
from .models import Contract, DocumentType, db
from .routes import bp


DEFAULT_DOCUMENT_TYPES = [
    ("Дефектовка", "Первичная дефектовочная ведомость"),
    ("Акт", "Акты выполненных работ и приемки"),
    ("Служебная записка", "Внутреннее согласование и служебки"),
    ("Счет", "Счета, КП и приложения"),
    ("Акт скрытых работ", "Специализированные строительно-монтажные акты"),
]

SQLITE_SCHEMA_PATCHES = {
    "contracts": {
        "nmck_2026": "TEXT",
        "contract_amount": "TEXT",
        "agreement_status": "TEXT",
        "agreement_number": "TEXT",
        "closing_documents": "TEXT",
        "performer": "TEXT",
        "comments": "TEXT",
    },
    "orders": {
        "work_type": "TEXT",
        "approval_owner": "TEXT",
    },
}


@event.listens_for(Engine, "connect")
def configure_sqlite(connection, _):
    if isinstance(connection, sqlite3.Connection):
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON;")
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA busy_timeout=30000;")
        cursor.close()


def create_app() -> Flask:
    app = Flask(
        __name__,
        instance_path=str(INSTANCE_DIR),
        instance_relative_config=True,
        template_folder=str(TEMPLATES_DIR),
        static_folder=str(STATIC_DIR),
    )
    app.config.from_object(Config)

    initialize_runtime_storage()
    INSTANCE_DIR.mkdir(parents=True, exist_ok=True)
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)

    db.init_app(app)
    app.register_blueprint(bp)

    @app.template_filter("date_ru")
    def date_ru(value):
        if not value:
            return "—"
        return value.strftime("%d.%m.%Y")

    @app.template_filter("datetime_ru")
    def datetime_ru(value):
        if not value:
            return "—"
        return value.strftime("%d.%m.%Y %H:%M")

    @app.errorhandler(RequestEntityTooLarge)
    def handle_large_file(_error):
        flash("Файл превышает допустимый лимит 25 МБ.", "error")
        return redirect(request.referrer or url_for("main.dashboard"))

    @app.errorhandler(404)
    def not_found(_error):
        return render_template("404.html"), 404

    @app.errorhandler(500)
    def internal_error(_error):
        db.session.rollback()
        return render_template("500.html"), 500

    with app.app_context():
        db.create_all()
        ensure_sqlite_schema()
        seed_initial_data()

    return app


def ensure_sqlite_schema() -> None:
    with db.engine.begin() as connection:
        existing_tables = {
            row[0]
            for row in connection.execute(
                text("SELECT name FROM sqlite_master WHERE type = 'table'")
            )
        }

        for table_name, columns in SQLITE_SCHEMA_PATCHES.items():
            if table_name not in existing_tables:
                continue

            existing_columns = {
                row[1] for row in connection.execute(text(f"PRAGMA table_info({table_name})"))
            }

            for column_name, definition in columns.items():
                if column_name not in existing_columns:
                    connection.execute(
                        text(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {definition}")
                    )


def initialize_runtime_storage() -> None:
    copy_bundled_directory(BUNDLE_DIR / "instance", INSTANCE_DIR)
    copy_bundled_directory(BUNDLE_DIR / "data", UPLOAD_DIR.parent)


def copy_bundled_directory(source: Path, destination: Path) -> None:
    if not source.exists() or destination.exists() or source.resolve() == destination.resolve():
        return

    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, destination)


def seed_initial_data() -> None:
    if DocumentType.query.count() == 0:
        for name, description in DEFAULT_DOCUMENT_TYPES:
            db.session.add(DocumentType(name=name, description=description, is_active=True))

    if Contract.query.count() == 0:
        current_year = datetime.now().year
        for lot_number in range(1, 10):
            db.session.add(
                Contract(
                    code=f"Лот {lot_number}/{current_year}",
                    title=f"Годовой контракт по лоту {lot_number}",
                    year=current_year,
                    notes="Создан автоматически при первом запуске приложения.",
                )
            )
    db.session.commit()
