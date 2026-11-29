from datetime import datetime

from sqlalchemy import JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from src.models.base import Base, new_id, utcnow


class Edition(Base):
    """复核清单版本。

    每次导入（含晚到对照补录）都生成或延展一个草稿版本，携带当时全部有效
    记录的快照。受影响工况逐个重算，全部成功后草稿才发布为当前版本；
    未算齐前当前版本指针仍指向上一版，现场继续查上一版清单。
    """

    __tablename__ = "editions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    parameter: Mapped[float]
    rows: Mapped[list] = mapped_column(JSON)
    affected_conditions: Mapped[list] = mapped_column(JSON, default=list)
    job_conditions: Mapped[list] = mapped_column(JSON, default=list)
    done_conditions: Mapped[list] = mapped_column(JSON, default=list)
    failed_conditions: Mapped[list] = mapped_column(JSON, default=list)
    leased_conditions: Mapped[list] = mapped_column(JSON, default=list)
    leased_at: Mapped[dict] = mapped_column(JSON, default=dict)
    # 工况键（press|stock）-> 该工况本版重算片段 {rows, fits, calibrations}
    fragments: Mapped[dict] = mapped_column(JSON, default=dict)
    attempts: Mapped[dict] = mapped_column(JSON, default=dict)
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(Text)
    lease: Mapped[str | None] = mapped_column(String(36))
    created_by: Mapped[str] = mapped_column(String(160))
    published_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow)


class EditionPointer(Base):
    """单行指针，指向当前发布的复核清单版本。"""

    __tablename__ = "edition_pointer"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: "current")
    edition_id: Mapped[str] = mapped_column(String(36))
    updated_at: Mapped[datetime] = mapped_column(default=utcnow)
