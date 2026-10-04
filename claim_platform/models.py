from datetime import datetime, timezone
import uuid

from sqlalchemy import String, Text, Date, DateTime, Integer, JSON, ForeignKey, UniqueConstraint, ForeignKeyConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def uid():
    return uuid.uuid4().hex


def now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}


class Timestamps:
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now, onupdate=now)


class Claimant(Timestamps, Base):
    __tablename__ = "claimants"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    name: Mapped[str] = mapped_column(String(150))
    phone: Mapped[str | None] = mapped_column(String(40))
    email: Mapped[str] = mapped_column(String(254), unique=True)


class Account(Timestamps, Base):
    __tablename__ = "accounts"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    password_hash: Mapped[str] = mapped_column(String(256))
    reset_hash: Mapped[str | None] = mapped_column(String(64), unique=True)
    reset_expires_at: Mapped[datetime | None] = mapped_column(DateTime)
    role: Mapped[str] = mapped_column(String(20), default="claimant")
    claimant_id: Mapped[str | None] = mapped_column(ForeignKey("claimants.id"), unique=True)


class Login(Base):
    __tablename__ = "login_sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime, index=True)


class AuthLimit(Base):
    __tablename__ = "auth_limits"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    attempts: Mapped[int] = mapped_column(Integer)
    expires_at: Mapped[datetime] = mapped_column(DateTime, index=True)


class SecurityEvent(Base):
    __tablename__ = "security_events"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    account_id: Mapped[str | None] = mapped_column(ForeignKey("accounts.id"), index=True)
    action: Mapped[str] = mapped_column(String(40))
    outcome: Mapped[str] = mapped_column(String(20))
    resource_id: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now, index=True)


class Policy(Timestamps, Base):
    __tablename__ = "policies"
    __table_args__ = (UniqueConstraint("id", "claimant_id", name="uq_policy_owner"), {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"})
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    claimant_id: Mapped[str] = mapped_column(ForeignKey("claimants.id"), index=True)
    policy_number: Mapped[str] = mapped_column(String(80), unique=True)
    normalized_number: Mapped[str] = mapped_column(String(80), unique=True)
    policy_type: Mapped[str] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(30), default="active")
    effective_start: Mapped[datetime] = mapped_column(Date)
    effective_end: Mapped[datetime] = mapped_column(Date)
    terms: Mapped[dict] = mapped_column(JSON, default=dict)


class Claim(Timestamps, Base):
    __tablename__ = "claims"
    __table_args__ = (
        ForeignKeyConstraint(["policy_id", "claimant_id"], ["policies.id", "policies.claimant_id"], name="fk_claim_policy_owner"),
        UniqueConstraint("claimant_id", "idempotency_key", name="uq_claim_request"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    claimant_id: Mapped[str] = mapped_column(ForeignKey("claimants.id"), index=True)
    policy_id: Mapped[str] = mapped_column(String(32), index=True)
    idempotency_key: Mapped[str] = mapped_column(String(100))
    incident_date: Mapped[datetime | None] = mapped_column(Date)
    incident_time: Mapped[str | None] = mapped_column(String(40))
    location: Mapped[str | None] = mapped_column(String(1000))
    description: Mapped[str | None] = mapped_column(Text)
    damage: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(40), default="draft", index=True)
    version: Mapped[int] = mapped_column(Integer, default=0)
    # Only workflow-specific state; identity/policy/evidence have separate tables.
    workflow: Mapped[dict] = mapped_column(JSON, default=dict)
    provenance: Mapped[dict] = mapped_column(JSON, default=dict)
    corrections: Mapped[dict] = mapped_column(JSON, default=dict)


class Turn(Base):
    __tablename__ = "conversation_turns"
    __table_args__ = (UniqueConstraint("claim_id", "turn_id", name="uq_claim_turn"), {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"})
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    claim_id: Mapped[str] = mapped_column(ForeignKey("claims.id"), index=True)
    turn_id: Mapped[str] = mapped_column(String(100))
    position: Mapped[int] = mapped_column(Integer)
    speaker: Mapped[str] = mapped_column(String(20))
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Evidence(Timestamps, Base):
    __tablename__ = "evidence"
    __table_args__ = (UniqueConstraint("claim_id", "request_key", name="uq_evidence_request"), {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"})
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    claim_id: Mapped[str] = mapped_column(ForeignKey("claims.id"), index=True)
    request_key: Mapped[str] = mapped_column(String(100))
    storage_key: Mapped[str] = mapped_column(String(100), unique=True)
    file_name: Mapped[str] = mapped_column(String(150))
    mime_type: Mapped[str] = mapped_column(String(40))
    byte_count: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    analysis_status: Mapped[str] = mapped_column(String(30), default="pending")
    verification_status: Mapped[str] = mapped_column(String(30), default="needs_review")
    details: Mapped[dict] = mapped_column(JSON, default=dict)
