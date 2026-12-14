from __future__ import annotations

from datetime import date
from pathlib import Path

from flask import (
    Blueprint,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    send_file,
    url_for,
)
from sqlalchemy import func, or_
from werkzeug.datastructures import FileStorage
from werkzeug.utils import secure_filename

from .models import Contract, DocumentType, Order, OrderDocument, db, document_counts_by_type
from .utils import (
    allowed_file,
    build_storage_name,
    create_backup_archive,
    format_file_size,
    parse_date,
    remove_empty_parent_dirs,
    safe_rmtree,
    safe_unlink,
)


bp = Blueprint("main", __name__)

ORDER_STATUS_CHOICES = {
    "new": "Новый",
    "in_review": "На согласовании",
    "in_progress": "В работе",
    "waiting_docs": "Ждет документы",
    "completed": "Завершен",
    "cancelled": "Отменен",
}

APPROVAL_OWNER_CHOICES = [
    "Технический отдел",
    "Главный инженер",
    "Советник",
    "Контрактная служба",
    "Юридический отдел",
    "Бухгалтерия",
    "Планово-экономический отдел",
    "Внутренний аудит",
]


@bp.app_context_processor
def inject_globals():
    return {
        "order_status_choices": ORDER_STATUS_CHOICES,
        "approval_owner_choices": APPROVAL_OWNER_CHOICES,
        "today": date.today(),
        "format_file_size": format_file_size,
    }


def form_value(name: str) -> str:
    return request.form.get(name, "").strip()


def optional_form_value(name: str) -> str | None:
    value = form_value(name)
    return value or None


def validate_approval_owner(value: str | None) -> bool:
    return value is None or value in APPROVAL_OWNER_CHOICES


@bp.route("/")
def dashboard():
    contracts = Contract.query.order_by(Contract.year.desc(), Contract.code.asc()).all()
    return render_template("dashboard.html", contracts=contracts)


@bp.post("/contracts/new")
def create_contract():
    code = form_value("code")
    title = form_value("title")
    year_raw = form_value("year")

    if not code or not title or not year_raw:
        flash("Для лота обязательно заполнить код, название и год.", "error")
        return redirect(url_for("main.dashboard"))

    try:
        year = int(year_raw)
    except ValueError:
        flash("Год лота должен быть числом.", "error")
        return redirect(url_for("main.dashboard"))

    exists = Contract.query.filter(func.lower(Contract.code) == code.lower()).first()
    if exists:
        flash(f"Лот с кодом '{code}' уже существует.", "error")
        return redirect(url_for("main.dashboard"))

    contract = Contract(
        code=code,
        title=title,
        year=year,
        nmck_2026=optional_form_value("nmck_2026"),
        contract_amount=optional_form_value("contract_amount"),
        agreement_status=optional_form_value("agreement_status"),
        agreement_number=optional_form_value("agreement_number"),
        closing_documents=optional_form_value("closing_documents"),
        performer=optional_form_value("performer"),
        notes=optional_form_value("notes"),
        comments=optional_form_value("comments"),
    )
    db.session.add(contract)
    db.session.commit()
    flash("Лот добавлен.", "success")
    return redirect(url_for("main.dashboard"))


@bp.get("/contracts/<int:contract_id>/edit")
def edit_contract(contract_id: int):
    contract = Contract.query.get_or_404(contract_id)
    return render_template("edit_contract.html", contract=contract)


@bp.post("/contracts/<int:contract_id>/update")
def update_contract(contract_id: int):
    contract = Contract.query.get_or_404(contract_id)
    code = form_value("code")
    title = form_value("title")
    year_raw = form_value("year")

    if not code or not title or not year_raw:
        flash("Проверьте код, название и год лота.", "error")
        return redirect(url_for("main.edit_contract", contract_id=contract.id))

    try:
        year = int(year_raw)
    except ValueError:
        flash("Год лота должен быть числом.", "error")
        return redirect(url_for("main.edit_contract", contract_id=contract.id))

    duplicate = (
        Contract.query.filter(
            func.lower(Contract.code) == code.lower(),
            Contract.id != contract.id,
        ).first()
    )
    if duplicate:
        flash(f"Лот с кодом '{code}' уже существует.", "error")
        return redirect(url_for("main.edit_contract", contract_id=contract.id))

    contract.code = code
    contract.title = title
    contract.year = year
    contract.nmck_2026 = optional_form_value("nmck_2026")
    contract.contract_amount = optional_form_value("contract_amount")
    contract.agreement_status = optional_form_value("agreement_status")
    contract.agreement_number = optional_form_value("agreement_number")
    contract.closing_documents = optional_form_value("closing_documents")
    contract.performer = optional_form_value("performer")
    contract.notes = optional_form_value("notes")
    contract.comments = optional_form_value("comments")
    db.session.commit()

    flash("Карточка лота обновлена.", "success")
    return redirect(url_for("main.dashboard"))


@bp.post("/contracts/<int:contract_id>/delete")
def delete_contract(contract_id: int):
    contract = Contract.query.get_or_404(contract_id)
    contract_code = contract.code
    upload_root = Path(current_app.config["UPLOAD_FOLDER"]) / str(contract.id)

    db.session.delete(contract)
    db.session.commit()
    safe_rmtree(upload_root)

    flash(f"Лот '{contract_code}' удален.", "success")
    return redirect(url_for("main.dashboard"))


@bp.route("/contracts/<int:contract_id>")
def contract_detail(contract_id: int):
    contract = Contract.query.get_or_404(contract_id)
    status_filter = request.args.get("status", "").strip()
    search_term = request.args.get("q", "").strip()

    query = Order.query.filter_by(contract_id=contract.id)
    if status_filter and status_filter in ORDER_STATUS_CHOICES:
        query = query.filter_by(status=status_filter)
    if search_term:
        like_term = f"%{search_term}%"
        query = query.filter(
            or_(
                Order.order_number.ilike(like_term),
                Order.title.ilike(like_term),
                Order.work_type.ilike(like_term),
                Order.description.ilike(like_term),
            )
        )

    orders = query.order_by(Order.updated_at.desc()).all()
    return render_template(
        "contract_detail.html",
        contract=contract,
        orders=orders,
        status_filter=status_filter,
        search_term=search_term,
    )


@bp.route("/contracts/<int:contract_id>/in-progress")
def contract_in_progress(contract_id: int):
    contract = Contract.query.get_or_404(contract_id)
    search_term = request.args.get("q", "").strip()

    query = Order.query.filter_by(contract_id=contract.id, status="in_progress")
    if search_term:
        like_term = f"%{search_term}%"
        query = query.filter(
            or_(
                Order.order_number.ilike(like_term),
                Order.title.ilike(like_term),
                Order.work_type.ilike(like_term),
                Order.description.ilike(like_term),
            )
        )

    orders = query.order_by(Order.updated_at.desc()).all()
    return render_template(
        "contract_active_orders.html",
        contract=contract,
        orders=orders,
        search_term=search_term,
    )


@bp.post("/contracts/<int:contract_id>/orders/new")
def create_order(contract_id: int):
    contract = Contract.query.get_or_404(contract_id)
    order_number = form_value("order_number")
    title = form_value("title")
    status = form_value("status") or "new"
    approval_owner = optional_form_value("approval_owner")

    if not order_number or not title:
        flash("У записи по лоту обязательны номер и название.", "error")
        return redirect(url_for("main.contract_detail", contract_id=contract.id))

    if status not in ORDER_STATUS_CHOICES:
        flash("Выбран некорректный статус.", "error")
        return redirect(url_for("main.contract_detail", contract_id=contract.id))

    if not validate_approval_owner(approval_owner):
        flash("Выберите корректное значение поля 'На согласовании у'.", "error")
        return redirect(url_for("main.contract_detail", contract_id=contract.id))

    try:
        requested_date = parse_date(request.form.get("requested_date"))
    except ValueError:
        flash("Дата поступления указана в неверном формате.", "error")
        return redirect(url_for("main.contract_detail", contract_id=contract.id))

    duplicate = Order.query.filter_by(contract_id=contract.id, order_number=order_number).first()
    if duplicate:
        flash(f"Запись с номером '{order_number}' уже существует в этом лоте.", "error")
        return redirect(url_for("main.contract_detail", contract_id=contract.id))

    order = Order(
        contract=contract,
        order_number=order_number,
        title=title,
        work_type=optional_form_value("work_type"),
        description=optional_form_value("description"),
        notes=optional_form_value("notes"),
        status=status,
        approval_owner=approval_owner,
        requested_date=requested_date,
    )
    db.session.add(order)
    db.session.commit()
    flash("Запись добавлена.", "success")
    return redirect(url_for("main.order_detail", order_id=order.id))


@bp.route("/orders/<int:order_id>")
def order_detail(order_id: int):
    order = Order.query.get_or_404(order_id)
    return render_template("order_detail.html", order=order)


@bp.route("/orders/<int:order_id>/documents")
def order_documents(order_id: int):
    order = Order.query.get_or_404(order_id)
    document_types = DocumentType.query.filter_by(is_active=True).order_by(DocumentType.name.asc()).all()
    search_term = request.args.get("q", "").strip()
    document_type_filter = request.args.get("document_type_id", "").strip()

    query = OrderDocument.query.filter_by(order_id=order.id).join(DocumentType)
    if document_type_filter.isdigit():
        query = query.filter(OrderDocument.document_type_id == int(document_type_filter))
    if search_term:
        like_term = f"%{search_term}%"
        query = query.filter(
            or_(
                OrderDocument.original_filename.ilike(like_term),
                OrderDocument.notes.ilike(like_term),
                DocumentType.name.ilike(like_term),
            )
        )

    documents = query.order_by(OrderDocument.uploaded_at.desc()).all()
    return render_template(
        "order_documents.html",
        order=order,
        document_types=document_types,
        documents=documents,
        search_term=search_term,
        document_type_filter=document_type_filter,
    )


@bp.post("/orders/<int:order_id>/update")
def update_order(order_id: int):
    order = Order.query.get_or_404(order_id)
    order_number = form_value("order_number")
    title = form_value("title")
    status = form_value("status")
    approval_owner = optional_form_value("approval_owner")

    if not order_number or not title or status not in ORDER_STATUS_CHOICES:
        flash("Проверьте номер, название и статус.", "error")
        return redirect(url_for("main.order_detail", order_id=order.id))

    if not validate_approval_owner(approval_owner):
        flash("Выберите корректное значение поля 'На согласовании у'.", "error")
        return redirect(url_for("main.order_detail", order_id=order.id))

    try:
        requested_date = parse_date(request.form.get("requested_date"))
        completed_date = parse_date(request.form.get("completed_date"))
    except ValueError:
        flash("Одна из дат указана в неверном формате.", "error")
        return redirect(url_for("main.order_detail", order_id=order.id))

    if completed_date and requested_date and completed_date < requested_date:
        flash("Дата завершения не может быть раньше даты поступления.", "error")
        return redirect(url_for("main.order_detail", order_id=order.id))

    duplicate = (
        Order.query.filter(
            Order.contract_id == order.contract_id,
            Order.order_number == order_number,
            Order.id != order.id,
        ).first()
    )
    if duplicate:
        flash("В этом лоте уже есть запись с таким номером.", "error")
        return redirect(url_for("main.order_detail", order_id=order.id))

    order.order_number = order_number
    order.title = title
    order.work_type = optional_form_value("work_type")
    order.status = status
    order.approval_owner = approval_owner
    order.requested_date = requested_date
    order.completed_date = completed_date
    order.description = optional_form_value("description")
    order.notes = optional_form_value("notes")
    db.session.commit()

    flash("Карточка обновлена.", "success")
    return redirect(url_for("main.order_detail", order_id=order.id))


@bp.post("/orders/<int:order_id>/documents/upload")
def upload_document(order_id: int):
    order = Order.query.get_or_404(order_id)
    uploaded_file: FileStorage | None = request.files.get("document_file")
    document_type_id = form_value("document_type_id")
    notes = optional_form_value("notes")

    if not uploaded_file or not uploaded_file.filename:
        flash("Выберите файл для загрузки.", "error")
        return redirect(url_for("main.order_documents", order_id=order.id))

    if not document_type_id.isdigit():
        flash("Выберите тип документа.", "error")
        return redirect(url_for("main.order_documents", order_id=order.id))

    document_type = DocumentType.query.get(int(document_type_id))
    if not document_type or not document_type.is_active:
        flash("Выбранный тип документа недоступен.", "error")
        return redirect(url_for("main.order_documents", order_id=order.id))

    original_filename = Path(uploaded_file.filename).name
    if not original_filename:
        flash("Не удалось определить имя файла.", "error")
        return redirect(url_for("main.order_documents", order_id=order.id))

    if not allowed_file(original_filename):
        flash("Недопустимый формат файла. Разрешены PDF, изображения и офисные документы.", "error")
        return redirect(url_for("main.order_documents", order_id=order.id))

    storage_name = build_storage_name(original_filename)
    target_dir = Path(current_app.config["UPLOAD_FOLDER"]) / str(order.contract_id) / str(order.id)
    target_dir.mkdir(parents=True, exist_ok=True)
    file_path = target_dir / storage_name

    try:
        uploaded_file.save(file_path)
    except OSError:
        flash("Не удалось сохранить файл. Проверьте права доступа к папке uploads.", "error")
        return redirect(url_for("main.order_documents", order_id=order.id))

    document = OrderDocument(
        order=order,
        document_type=document_type,
        original_filename=original_filename,
        stored_filename=storage_name,
        relative_path=file_path.relative_to(Path(current_app.config["UPLOAD_FOLDER"])).as_posix(),
        size_bytes=file_path.stat().st_size,
        notes=notes,
    )
    db.session.add(document)
    db.session.commit()

    flash("Документ загружен.", "success")
    return redirect(url_for("main.order_documents", order_id=order.id))


@bp.get("/documents/<int:document_id>/download")
def download_document(document_id: int):
    document = OrderDocument.query.get_or_404(document_id)
    file_path = Path(current_app.config["UPLOAD_FOLDER"]) / document.relative_path
    if not file_path.exists():
        flash("Файл не найден на диске.", "error")
        return redirect(url_for("main.order_documents", order_id=document.order_id))
    safe_name = secure_filename(document.original_filename) or document.stored_filename
    return send_file(file_path, as_attachment=True, download_name=safe_name)


@bp.post("/documents/<int:document_id>/delete")
def delete_document(document_id: int):
    document = OrderDocument.query.get_or_404(document_id)
    order_id = document.order_id
    file_path = Path(current_app.config["UPLOAD_FOLDER"]) / document.relative_path
    parent_dir = file_path.parent

    db.session.delete(document)
    db.session.commit()
    safe_unlink(file_path)
    remove_empty_parent_dirs(Path(current_app.config["UPLOAD_FOLDER"]), parent_dir)

    flash("Документ удален.", "success")
    return redirect(request.referrer or url_for("main.order_documents", order_id=order_id))


@bp.route("/settings")
def settings():
    document_types = DocumentType.query.order_by(DocumentType.is_active.desc(), DocumentType.name.asc()).all()
    type_usage = {name: count for name, count in document_counts_by_type()}
    return render_template("settings.html", document_types=document_types, type_usage=type_usage)


@bp.post("/settings/document-types")
def add_document_type():
    name = form_value("name")
    description = optional_form_value("description")

    if not name:
        flash("Название типа документа не может быть пустым.", "error")
        return redirect(url_for("main.settings"))

    duplicate = DocumentType.query.filter(func.lower(DocumentType.name) == name.lower()).first()
    if duplicate:
        flash("Такой тип документа уже существует.", "error")
        return redirect(url_for("main.settings"))

    doc_type = DocumentType(name=name, description=description)
    db.session.add(doc_type)
    db.session.commit()

    flash("Тип документа добавлен.", "success")
    return redirect(url_for("main.settings"))


@bp.post("/settings/document-types/<int:document_type_id>/toggle")
def toggle_document_type(document_type_id: int):
    document_type = DocumentType.query.get_or_404(document_type_id)
    document_type.is_active = not document_type.is_active
    db.session.commit()

    status_text = "активирован" if document_type.is_active else "отключен"
    flash(f"Тип документа '{document_type.name}' {status_text}.", "success")
    return redirect(url_for("main.settings"))


@bp.post("/settings/document-types/<int:document_type_id>/delete")
def delete_document_type(document_type_id: int):
    document_type = DocumentType.query.get_or_404(document_type_id)
    usage_count = OrderDocument.query.filter_by(document_type_id=document_type.id).count()

    if usage_count:
        flash("Нельзя удалить тип документа, который уже используется. Можно только отключить его.", "error")
        return redirect(url_for("main.settings"))

    db.session.delete(document_type)
    db.session.commit()
    flash("Тип документа удален.", "success")
    return redirect(url_for("main.settings"))


@bp.get("/settings/backup")
def download_backup():
    archive_path = create_backup_archive()
    return send_file(archive_path, as_attachment=True, download_name=archive_path.name)
