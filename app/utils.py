from __future__ import annotations

import sqlite3
import shutil
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from flask import current_app
from werkzeug.utils import secure_filename


def allowed_file(filename: str) -> bool:
    if "." not in filename:
        return False
    extension = filename.rsplit(".", 1)[1].lower()
    return extension in current_app.config["ALLOWED_EXTENSIONS"]


def build_storage_name(filename: str) -> str:
    safe_name = secure_filename(filename)
    stem = Path(safe_name).stem or "document"
    suffix = Path(safe_name).suffix.lower()
    return f"{stem}_{uuid4().hex}{suffix}"


def parse_date(value: str | None):
    if not value:
        return None
    return datetime.strptime(value, "%Y-%m-%d").date()


def format_file_size(size_bytes: int) -> str:
    units = ["Б", "КБ", "МБ", "ГБ"]
    size = float(size_bytes)
    for unit in units:
        if size < 1024 or unit == units[-1]:
            return f"{size:.1f} {unit}" if unit != "Б" else f"{int(size)} {unit}"
        size /= 1024
    return f"{size_bytes} Б"


def safe_unlink(file_path: Path) -> None:
    if file_path.exists():
        try:
            file_path.unlink()
        except FileNotFoundError:
            pass


def safe_rmtree(target_path: Path) -> None:
    if target_path.exists():
        shutil.rmtree(target_path, ignore_errors=True)


def create_backup_archive() -> Path:
    backup_root = Path(current_app.config["BACKUP_FOLDER"])
    backup_root.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    archive_path = backup_root / f"document_control_backup_{timestamp}.zip"
    db_path = Path(current_app.instance_path) / "document_control.db"
    uploads_path = Path(current_app.config["UPLOAD_FOLDER"])

    with tempfile.TemporaryDirectory() as temp_dir:
        temp_dir_path = Path(temp_dir)
        temp_db_path = temp_dir_path / "document_control.db"

        with sqlite3.connect(db_path, timeout=30) as source_conn, sqlite3.connect(temp_db_path, timeout=30) as target_conn:
            source_conn.execute("PRAGMA busy_timeout=30000;")
            source_conn.backup(target_conn)

        readme_path = temp_dir_path / "README-backup.txt"
        readme_path.write_text(
            "Архив содержит резервную копию базы SQLite и папку uploads со всеми документами.\n",
            encoding="utf-8",
        )

        with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.write(temp_db_path, arcname="backup/document_control.db")
            archive.write(readme_path, arcname="backup/README-backup.txt")
            if uploads_path.exists():
                for file_path in uploads_path.rglob("*"):
                    if file_path.is_file():
                        relative_upload_path = file_path.relative_to(uploads_path).as_posix()
                        archive.write(file_path, arcname=f"backup/uploads/{relative_upload_path}")

    return archive_path


def remove_empty_parent_dirs(base_dir: Path, starting_dir: Path) -> None:
    current = starting_dir
    while current != base_dir and current.exists():
        if any(current.iterdir()):
            break
        try:
            current.rmdir()
        except OSError:
            break
        current = current.parent
