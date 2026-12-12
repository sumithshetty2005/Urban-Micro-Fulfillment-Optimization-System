import enum
from datetime import datetime

from geoalchemy2 import Geography
from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Enum,
    Float,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class DeliveryStatus(str, enum.Enum):
    PENDING = "PENDING"
    ASSIGNED = "ASSIGNED"
    DELIVERED = "DELIVERED"


class UserRole(str, enum.Enum):
    ADMIN = "ADMIN"
    PRICING_ANALYST = "PRICING_ANALYST"
    DISPATCHER = "DISPATCHER"
    VIEWER = "VIEWER"


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True, nullable=False)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[UserRole] = mapped_column(Enum(UserRole, name="userrole"), nullable=False)
    tenant_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class Transaction(Base):
    __tablename__ = "transactions"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "sku_id",
            "store_id",
            "timestamp",
            name="uq_transactions_tenant_idempotency",
        ),
        Index("ix_transactions_sku_timestamp", "sku_id", "timestamp"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    sku_id: Mapped[str] = mapped_column(String(100), nullable=False)
    store_id: Mapped[str] = mapped_column(String(100), nullable=False, default="default")
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price: Mapped[float] = mapped_column(Float, nullable=False)
    wholesale_cost: Mapped[float] = mapped_column(Float, nullable=False, default=0)
    competitor_price: Mapped[float] = mapped_column(Float, nullable=False)
    promo_flag: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    temperature: Mapped[float] = mapped_column(Float, nullable=False, default=0)
    rain: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    weekend: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    festival: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    holiday: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    time_of_day: Mapped[str] = mapped_column(String(30), nullable=False, default="Morning")
    tenant_id: Mapped[str] = mapped_column(
        String(100), nullable=False, default="default", index=True
    )


class Delivery(Base):
    __tablename__ = "deliveries"
    __table_args__ = (
        Index("ix_deliveries_customer_location", "customer_location", postgresql_using="gist"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_id: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    customer_location = mapped_column(Geography(geometry_type="POINT", srid=4326), nullable=False)
    weight_kg: Mapped[float] = mapped_column(Float, nullable=False)
    time_window_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    time_window_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[DeliveryStatus] = mapped_column(
        Enum(DeliveryStatus, name="deliverystatus"), nullable=False, default=DeliveryStatus.PENDING
    )
    batch_id: Mapped[str | None] = mapped_column(String(100))
    tenant_id: Mapped[str] = mapped_column(
        String(100), nullable=False, default="default", index=True
    )


class PricingRun(Base):
    __tablename__ = "pricing_runs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    sku_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    parameters: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    output: Mapped[dict] = mapped_column(JSON, nullable=False)
    audit_trail: Mapped[str | None] = mapped_column(Text)
    tenant_id: Mapped[str] = mapped_column(
        String(100), nullable=False, default="default", index=True
    )


class RoutingRun(Base):
    __tablename__ = "routing_runs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    parameters: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    output: Mapped[dict] = mapped_column(JSON, nullable=False)
    audit_trail: Mapped[str | None] = mapped_column(Text)
    tenant_id: Mapped[str] = mapped_column(
        String(100), nullable=False, default="default", index=True
    )


class JobRecord(Base):
    __tablename__ = "jobs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    task_name: Mapped[str] = mapped_column(String(100), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="PENDING", index=True)
    progress: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    stage: Mapped[str] = mapped_column(String(200), nullable=False, default="Queued")
    request_payload: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    result: Mapped[dict | None] = mapped_column(JSON)
    error: Mapped[dict | None] = mapped_column(JSON)
    job_metadata: Mapped[dict] = mapped_column("metadata", JSON, nullable=False, default=dict)
    tenant_id: Mapped[str] = mapped_column(
        String(100), nullable=False, default="default", index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
