
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    JSON,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class GmailEmailClassification(Base):
    __tablename__ = "email_classifications"

    __table_args__ = (
        UniqueConstraint(
            "gmail_message_record_id",
            name="uq_email_classification_gmail_message",
        ),
    )

    id: Mapped[int] = mapped_column(
        primary_key=True,
        index=True,
    )

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    gmail_message_record_id: Mapped[int] = mapped_column(
        ForeignKey("gmail_messages.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    thread_id: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    email_body: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    email_category: Mapped[str] = mapped_column(
        String(40),
        nullable=False,
        default="uncertain",
        server_default="uncertain",
        index=True,
    )

    confidence: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
    )

    attachment_classifications: Mapped[list | None] = mapped_column(
        JSON,
        nullable=True,
    )

    requested_role_hint: Mapped[str | None] = mapped_column(
        String(500),
        nullable=True,
    )

    classification_summary: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    processing_status: Mapped[str] = mapped_column(
        String(40),
        nullable=False,
        default="pending",
        server_default="pending",
        index=True,
    )

    review_status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="pending",
        server_default="pending",
        index=True,
    )

    error_message: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class HRNotification(Base):
    __tablename__ = "hr_notifications"

    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "gmail_message_record_id",
            "notification_type",
            name="uq_hr_notification_user_message_type",
        ),
    )

    id: Mapped[int] = mapped_column(
        primary_key=True,
        index=True,
    )

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    gmail_message_record_id: Mapped[int] = mapped_column(
        ForeignKey("gmail_messages.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    notification_type: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )

    title: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    message: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    is_read: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default="false",
        index=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
