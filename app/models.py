from __future__ import annotations

from datetime import date, datetime

from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import func
from sqlalchemy.orm import Mapped, mapped_column, relationship


db = SQLAlchemy()


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    )


class Contract(TimestampMixin, db.Model):
    __tablename__ = "contracts"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(db.String(64), nullable=False, unique=True)
    title: Mapped[str] = mapped_column(db.String(255), nullable=False)
    year: Mapped[int] = mapped_column(nullable=False)
    nmck_2026: Mapped[str | None] = mapped_column(db.String(128))
    contract_amount: Mapped[str | None] = mapped_column(db.String(128))
    agreement_status: Mapped[str | None] = mapped_column(db.String(120))
    agreement_number: Mapped[str | None] = mapped_column(db.String(120))
    closing_documents: Mapped[str | None] = mapped_column(db.Text())
    performer: Mapped[str | None] = mapped_column(db.String(255))
    notes: Mapped[str | None] = mapped_column(db.Text())
    comments: Mapped[str | None] = mapped_column(db.Text())

    orders: Mapped[list["Order"]] = relationship(
        back_populates="contract",
        cascade="all, delete-orphan",
        order_by="desc(Order.created_at)",
    )

    @property
    def in_progress_orders_count(self) -> int:
        return sum(1 for order in self.orders if order.status == "in_progress")

    @property
    def open_orders_count(self) -> int:
        return sum(1 for order in self.orders if order.status not in {"completed", "cancelled"})

    @property
    def completed_orders_count(self) -> int:
        return sum(1 for order in self.orders if order.status == "completed")

    @property
    def documents_count(self) -> int:
        return sum(len(order.documents) for order in self.orders)

    @property
    def agreement_status_number(self) -> str | None:
        parts = [value for value in [self.agreement_status, self.agreement_number] if value]
        return " / ".join(parts) if parts else None


class Order(TimestampMixin, db.Model):
    __tablename__ = "orders"

    id: Mapped[int] = mapped_column(primary_key=True)
    contract_id: Mapped[int] = mapped_column(db.ForeignKey("contracts.id"), nullable=False, index=True)
    order_number: Mapped[str] = mapped_column(db.String(64), nullable=False)
    title: Mapped[str] = mapped_column(db.String(255), nullable=False)
    work_type: Mapped[str | None] = mapped_column(db.String(255))
    description: Mapped[str | None] = mapped_column(db.Text())
    notes: Mapped[str | None] = mapped_column(db.Text())
    status: Mapped[str] = mapped_column(db.String(32), nullable=False, default="new", index=True)
    approval_owner: Mapped[str | None] = mapped_column(db.String(120))
    requested_date: Mapped[date | None]
    due_date: Mapped[date | None]
    completed_date: Mapped[date | None]

    contract: Mapped["Contract"] = relationship(back_populates="orders")
    documents: Mapped[list["OrderDocument"]] = relationship(
        back_populates="order",
        cascade="all, delete-orphan",
        order_by="desc(OrderDocument.uploaded_at)",
    )

    __table_args__ = (db.UniqueConstraint("contract_id", "order_number", name="uq_contract_order_number"),)

    @property
    def is_overdue(self) -> bool:
        if not self.due_date or self.status in {"completed", "cancelled"}:
            return False
        return self.due_date < datetime.utcnow().date()

    @property
    def documents_count(self) -> int:
        return len(self.documents)


class DocumentType(TimestampMixin, db.Model):
    __tablename__ = "document_types"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(db.String(120), nullable=False, unique=True)
    description: Mapped[str | None] = mapped_column(db.String(255))
    is_active: Mapped[bool] = mapped_column(default=True, nullable=False)

    documents: Mapped[list["OrderDocument"]] = relationship(back_populates="document_type")


class OrderDocument(db.Model):
    __tablename__ = "order_documents"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(db.ForeignKey("orders.id"), nullable=False, index=True)
    document_type_id: Mapped[int] = mapped_column(db.ForeignKey("document_types.id"), nullable=False, index=True)
    original_filename: Mapped[str] = mapped_column(db.String(255), nullable=False)
    stored_filename: Mapped[str] = mapped_column(db.String(255), nullable=False, unique=True)
    relative_path: Mapped[str] = mapped_column(db.String(255), nullable=False)
    size_bytes: Mapped[int] = mapped_column(nullable=False)
    notes: Mapped[str | None] = mapped_column(db.String(255))
    uploaded_at: Mapped[datetime] = mapped_column(default=datetime.utcnow, nullable=False)

    order: Mapped["Order"] = relationship(back_populates="documents")
    document_type: Mapped["DocumentType"] = relationship(back_populates="documents")


def document_counts_by_type():
    return (
        db.session.query(DocumentType.name, func.count(OrderDocument.id))
        .outerjoin(OrderDocument, OrderDocument.document_type_id == DocumentType.id)
        .group_by(DocumentType.id)
        .all()
    )
