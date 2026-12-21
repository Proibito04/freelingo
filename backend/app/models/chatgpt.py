from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class ChatGPTConnection(Base):
    """One private account list and at most one renewable grant per FreeLingo user."""

    __tablename__ = "chatgpt_connections"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    encrypted_profiles: Mapped[str] = mapped_column(Text)
    grant_id: Mapped[str | None] = mapped_column(String(36))
    problem: Mapped[str | None] = mapped_column(String(32))
