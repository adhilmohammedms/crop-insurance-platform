"""
Database tables.

Money is always a whole number of paise. Times are stored in UTC and shown in Indian time.
Personal details (names, phone numbers, account numbers, photos, full rejection text) live only here
and in the files folder. The blockchain gets IDs, amounts and fingerprints.
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any, Optional

from sqlalchemy import (
    BigInteger, Boolean, CheckConstraint, Date, DateTime, Float, ForeignKey, Index, Integer, SmallInteger,
    String, Text, UniqueConstraint, func, text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    type_annotation_map = {
        dt.datetime: DateTime(timezone=True),
        dict[str, Any]: JSONB,
        list[Any]: JSONB,
        uuid.UUID: UUID(as_uuid=True),
    }


def pk() -> Mapped[uuid.UUID]:
    return mapped_column(primary_key=True, default=uuid.uuid4)


def created() -> Mapped[dt.datetime]:
    return mapped_column(server_default=func.now())


# ---------------------------------------------------------------- people

class User(Base):
    """Farmers sign in with a phone number, officers with an officer ID."""
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = pk()
    role: Mapped[str] = mapped_column(String(10))
    login: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(80))
    password_hash: Mapped[str] = mapped_column(String(200))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[dt.datetime] = created()

    farmer: Mapped[Optional["Farmer"]] = relationship(back_populates="user", uselist=False)
    __table_args__ = (
        UniqueConstraint("role", "login"),
        CheckConstraint("role in ('farmer', 'officer')", name="role_known"),
    )


class Farmer(Base):
    __tablename__ = "farmers"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), primary_key=True)
    number: Mapped[int] = mapped_column(Integer, unique=True)          # also picks the blockchain account
    code: Mapped[str] = mapped_column(String(20), unique=True)         # FRM-0001
    phone: Mapped[str] = mapped_column(String(15), unique=True)
    village: Mapped[str] = mapped_column(String(80))
    district: Mapped[str] = mapped_column(String(80))
    state: Mapped[str] = mapped_column(String(80))
    account_name: Mapped[str] = mapped_column(String(80))
    account_number: Mapped[str] = mapped_column(String(20))
    bank_code: Mapped[str] = mapped_column(String(15))
    wallet: Mapped[Optional[str]] = mapped_column(String(42), unique=True)     # test-rupee account, filled in by the worker with the first policy
    salt: Mapped[str] = mapped_column(String(64))                      # keeps fingerprints unguessable
    user: Mapped[User] = relationship(back_populates="farmer")
    plots: Mapped[list["Plot"]] = relationship(back_populates="farmer", order_by="Plot.number")


class LoginSession(Base):
    __tablename__ = "sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    role: Mapped[str] = mapped_column(String(10))
    created_at: Mapped[dt.datetime] = created()
    expires_at: Mapped[dt.datetime]
    last_seen_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())


class LoginAttempt(Base):
    __tablename__ = "login_attempts"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(20))
    login: Mapped[str] = mapped_column(String(80))
    address: Mapped[str] = mapped_column(String(64))
    ok: Mapped[bool]
    at: Mapped[dt.datetime] = created()
    __table_args__ = (Index("ix_attempt_login", "kind", "login", "at"), Index("ix_attempt_address", "kind", "address", "at"))


# ---------------------------------------------------------------- insurance

class Plot(Base):
    __tablename__ = "plots"
    id: Mapped[uuid.UUID] = pk()
    number: Mapped[int] = mapped_column(Integer, unique=True)
    code: Mapped[str] = mapped_column(String(20), unique=True)         # FLD-0001
    farmer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("farmers.user_id"), index=True)
    name: Mapped[str] = mapped_column(String(60))
    survey_number: Mapped[str] = mapped_column(String(30))
    crop: Mapped[str] = mapped_column(String(30))
    area_ares: Mapped[int] = mapped_column(Integer)                    # 100 ares = 1 hectare
    village: Mapped[str] = mapped_column(String(80))
    latitude: Mapped[Optional[float]] = mapped_column(Float)
    longitude: Mapped[Optional[float]] = mapped_column(Float)
    created_at: Mapped[dt.datetime] = created()
    farmer: Mapped[Farmer] = relationship(back_populates="plots")
    __table_args__ = (CheckConstraint("area_ares > 0", name="area_positive"),)


class Product(Base):
    """An insurance policy on offer."""
    __tablename__ = "products"
    code: Mapped[str] = mapped_column(String(20), primary_key=True)
    position: Mapped[int] = mapped_column(SmallInteger, default=0)
    name: Mapped[str] = mapped_column(String(80))
    summary: Mapped[str] = mapped_column(String(300))
    causes: Mapped[list[Any]]
    crops: Mapped[list[Any]]
    cover_per_hectare: Mapped[int] = mapped_column(BigInteger)         # paise
    premium_per_hectare: Mapped[int] = mapped_column(BigInteger)       # paise, shown for information only
    trigger_bps: Mapped[int] = mapped_column(Integer)                  # damage from which the policy normally pays
    duration_days: Mapped[int] = mapped_column(Integer)


class Policy(Base):
    """A policy taken by one farmer for one plot."""
    __tablename__ = "policies"
    id: Mapped[uuid.UUID] = pk()
    number: Mapped[int] = mapped_column(Integer, unique=True)
    code: Mapped[str] = mapped_column(String(24), unique=True)         # PLC-2026-0001
    product_code: Mapped[str] = mapped_column(ForeignKey("products.code"))
    farmer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("farmers.user_id"), index=True)
    plot_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("plots.id"), index=True)
    sum_insured: Mapped[int] = mapped_column(BigInteger)               # paise
    premium: Mapped[int] = mapped_column(BigInteger)
    trigger_bps: Mapped[int] = mapped_column(Integer)
    start_date: Mapped[dt.date] = mapped_column(Date)
    end_date: Mapped[dt.date] = mapped_column(Date)                    # last covered day
    chain_state: Mapped[str] = mapped_column(String(12), default="waiting")
    chain_tx: Mapped[Optional[str]] = mapped_column(String(66))
    chain_at: Mapped[Optional[dt.datetime]]
    created_at: Mapped[dt.datetime] = created()
    product: Mapped[Product] = relationship()
    plot: Mapped[Plot] = relationship()
    farmer: Mapped[Farmer] = relationship()
    __table_args__ = (
        CheckConstraint("sum_insured > 0", name="sum_positive"),
        CheckConstraint("end_date > start_date", name="dates_ordered"),
        CheckConstraint("chain_state in ('waiting', 'recorded', 'failed')", name="chain_state_known"),
    )


class Claim(Base):
    __tablename__ = "claims"
    id: Mapped[uuid.UUID] = pk()
    number: Mapped[int] = mapped_column(Integer, unique=True)
    code: Mapped[str] = mapped_column(String(24), unique=True)         # CLM-2026-000001
    farmer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("farmers.user_id"), index=True)
    policy_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("policies.id"), index=True)
    plot_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("plots.id"))
    previous_claim_id: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey("claims.id"), unique=True)

    crop: Mapped[str] = mapped_column(String(30))
    cause: Mapped[str] = mapped_column(String(30))
    damage_at: Mapped[dt.datetime]
    damage_date: Mapped[dt.date] = mapped_column(Date)                 # Indian calendar day
    description: Mapped[str] = mapped_column(Text)
    account_name: Mapped[str] = mapped_column(String(80))              # as it was when the claim was sent
    account_number: Mapped[str] = mapped_column(String(20))
    bank_code: Mapped[str] = mapped_column(String(15))

    status: Mapped[str] = mapped_column(String(12), default="pending")
    damage_bps: Mapped[Optional[int]] = mapped_column(Integer)         # None = needs manual assessment
    evidence_checks: Mapped[list[Any]] = mapped_column(default=list)

    # exactly what is written on the chain, so the Verify button can compare
    photos_hash: Mapped[str] = mapped_column(String(66))
    account_hash: Mapped[str] = mapped_column(String(66))
    details_hash: Mapped[str] = mapped_column(String(66))
    chain_state: Mapped[str] = mapped_column(String(12), default="waiting")
    chain_tx: Mapped[Optional[str]] = mapped_column(String(66))
    chain_at: Mapped[Optional[dt.datetime]]

    idempotency_key: Mapped[uuid.UUID] = mapped_column(unique=True)    # a double tap makes one claim
    submitted_at: Mapped[dt.datetime] = created()

    farmer: Mapped[Farmer] = relationship()
    policy: Mapped[Policy] = relationship()
    plot: Mapped[Plot] = relationship()
    previous: Mapped[Optional["Claim"]] = relationship(remote_side=[id], foreign_keys=[previous_claim_id])
    files: Mapped[list["ClaimFile"]] = relationship(back_populates="claim", order_by="ClaimFile.created_at")
    scans: Mapped[list["Scan"]] = relationship(back_populates="claim", order_by="Scan.created_at")
    decision: Mapped[Optional["Decision"]] = relationship(back_populates="claim", uselist=False)
    __table_args__ = (
        CheckConstraint("status in ('pending', 'processing', 'approved', 'rejected')", name="status_known"),
        CheckConstraint("damage_bps is null or damage_bps between 0 and 10000", name="damage_range"),
        CheckConstraint("chain_state in ('waiting', 'recorded', 'failed')", name="chain_state_known"),
        # one open claim per field and day; a rejected one may be corrected and sent again
        Index("uq_claim_field_day", "plot_id", "damage_date", unique=True, postgresql_where=text("status <> 'rejected'")),
        Index("ix_claim_status", "status", "submitted_at"),
    )


class ClaimFile(Base):
    """A photo or an aerial image. Uploaded first, attached to a claim when the claim is sent."""
    __tablename__ = "claim_files"
    id: Mapped[uuid.UUID] = pk()
    claim_id: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey("claims.id"), index=True)
    uploaded_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    kind: Mapped[str] = mapped_column(String(10))
    image_type: Mapped[Optional[str]] = mapped_column(String(10))
    looks_like: Mapped[Optional[str]] = mapped_column(String(12))      # what an aerial image looks like, may differ from the choice
    path: Mapped[str] = mapped_column(String(200))                     # inside the files folder
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    shown_sha256: Mapped[Optional[str]] = mapped_column(String(64))    # of the preview and the thumbnail, which people look at
    size: Mapped[int] = mapped_column(BigInteger)
    media_type: Mapped[str] = mapped_column(String(40))
    width: Mapped[int]
    height: Mapped[int]
    taken_at: Mapped[Optional[dt.datetime]]                            # from the photo itself, if present
    latitude: Mapped[Optional[float]] = mapped_column(Float)
    longitude: Mapped[Optional[float]] = mapped_column(Float)
    client_key: Mapped[Optional[uuid.UUID]] = mapped_column(unique=True)  # a retried upload is stored once
    source_id: Mapped[Optional[uuid.UUID]]                             # picture kept from a rejected claim: same stored file
    created_at: Mapped[dt.datetime] = created()
    claim: Mapped[Optional[Claim]] = relationship(back_populates="files")
    __table_args__ = (
        CheckConstraint("kind in ('photo', 'aerial')", name="kind_known"),
        CheckConstraint("(kind = 'aerial') = (image_type is not null)", name="aerial_has_type"),
        CheckConstraint("image_type is null or image_type in ('infrared', 'colour')", name="image_type_known"),
    )


class Scan(Base):
    """
    One run of the flood model on one aerial image. It starts while the farmer is still filling in the
    form, so it belongs to the file first and is linked to the claim when the claim is sent.
    """
    __tablename__ = "scans"
    id: Mapped[uuid.UUID] = pk()
    claim_id: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey("claims.id"), index=True)
    file_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("claim_files.id"), index=True)
    outline: Mapped[Optional[list[Any]]]                               # field outline, 0..1 image coordinates
    gsd_m: Mapped[Optional[float]] = mapped_column(Float)              # metres per pixel, if the officer knows it
    requested_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    state: Mapped[str] = mapped_column(String(10), default="queued")
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_try_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    lease_until: Mapped[Optional[dt.datetime]]
    error: Mapped[Optional[str]] = mapped_column(String(300))
    flood_bps: Mapped[Optional[int]] = mapped_column(Integer)
    source_id: Mapped[Optional[uuid.UUID]]                             # result kept from a rejected claim
    result: Mapped[Optional[dict[str, Any]]]
    created_at: Mapped[dt.datetime] = created()
    finished_at: Mapped[Optional[dt.datetime]]
    claim: Mapped[Optional[Claim]] = relationship(back_populates="scans")
    file: Mapped[ClaimFile] = relationship()
    __table_args__ = (
        CheckConstraint("state in ('queued', 'running', 'done', 'failed')", name="state_known"),
        Index("uq_scan_active", "file_id", unique=True, postgresql_where=text("state in ('queued', 'running')")),
    )


class Decision(Base):
    """The officer's decision. One per claim, for good."""
    __tablename__ = "decisions"
    id: Mapped[uuid.UUID] = pk()
    claim_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("claims.id"), unique=True)
    officer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    kind: Mapped[str] = mapped_column(String(10))
    amount: Mapped[Optional[int]] = mapped_column(BigInteger)          # paise
    transaction_number: Mapped[Optional[str]] = mapped_column(String(30), unique=True)
    reason_type: Mapped[Optional[str]] = mapped_column(String(30))
    reason_text: Mapped[Optional[str]] = mapped_column(Text)
    reason_hash: Mapped[Optional[str]] = mapped_column(String(66))
    created_at: Mapped[dt.datetime] = created()
    chain_tx: Mapped[Optional[str]] = mapped_column(String(66))
    chain_at: Mapped[Optional[dt.datetime]]                            # block time: when it became final
    claim: Mapped[Claim] = relationship(back_populates="decision")
    officer: Mapped[User] = relationship()
    __table_args__ = (
        CheckConstraint("kind in ('approve', 'reject')", name="kind_known"),
        CheckConstraint("(kind = 'approve') = (amount is not null and amount > 0)", name="approve_has_amount"),
        CheckConstraint("(kind = 'approve') = (transaction_number is not null)", name="approve_has_txn"),
        CheckConstraint("(kind = 'reject') = (reason_text is not null)", name="reject_has_reason"),
    )


class BankTransaction(Base):
    """Simulated bank entry that mirrors a token payment. No real money moves."""
    __tablename__ = "bank_transactions"
    id: Mapped[uuid.UUID] = pk()
    transaction_number: Mapped[str] = mapped_column(String(30), unique=True)
    claim_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("claims.id"), unique=True)
    from_account: Mapped[str] = mapped_column(String(80))
    to_name: Mapped[str] = mapped_column(String(80))
    to_account: Mapped[str] = mapped_column(String(20))
    to_bank_code: Mapped[str] = mapped_column(String(15))
    amount: Mapped[int] = mapped_column(BigInteger)
    at: Mapped[dt.datetime]
    chain_tx: Mapped[str] = mapped_column(String(66))


# ---------------------------------------------------------------- plumbing

class ChainJob(Base):
    """
    Work waiting to be written to the blockchain. Saved in the same database transaction as the claim
    or decision itself, so nothing is lost when the chain or the server is down.
    """
    __tablename__ = "chain_jobs"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(10))
    policy_id: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey("policies.id"))
    claim_id: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey("claims.id"), index=True)
    decision_id: Mapped[Optional[uuid.UUID]]
    state: Mapped[str] = mapped_column(String(10), default="waiting")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_try_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    tx_hash: Mapped[Optional[str]] = mapped_column(String(66))         # saved before it is sent
    raw_tx: Mapped[Optional[str]] = mapped_column(Text)
    error: Mapped[Optional[str]] = mapped_column(String(300))
    created_at: Mapped[dt.datetime] = created()
    done_at: Mapped[Optional[dt.datetime]]
    __table_args__ = (
        CheckConstraint("kind in ('policy', 'claim', 'evidence', 'approve', 'reject')", name="kind_known"),
        CheckConstraint("state in ('waiting', 'done', 'failed')", name="state_known"),
        Index("ix_chain_jobs_open", "id", postgresql_where=text("state = 'waiting'")),
    )


class ChainDeployment(Base):
    """
    Where the contracts live. One row. A new, empty chain made from the same settings has the same
    first block, so the block in which our first contract was created is what ties the database to one chain.
    """
    __tablename__ = "chain_deployment"
    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    genesis_hash: Mapped[str] = mapped_column(String(66))
    chain_id: Mapped[int] = mapped_column(BigInteger)
    addresses: Mapped[dict[str, Any]]
    ready: Mapped[bool] = mapped_column(Boolean, default=False)
    anchor_block: Mapped[Optional[int]] = mapped_column(BigInteger)
    anchor_hash: Mapped[Optional[str]] = mapped_column(String(66))
    problem: Mapped[Optional[str]] = mapped_column(String(300))        # set while chain and database do not belong together
    created_at: Mapped[dt.datetime] = created()
    __table_args__ = (CheckConstraint("id = 1", name="single_row"),)


class Notification(Base):
    __tablename__ = "notifications"
    id: Mapped[uuid.UUID] = pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    claim_id: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey("claims.id"))
    kind: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(120))
    body: Mapped[str] = mapped_column(String(300))
    created_at: Mapped[dt.datetime] = created()
    read_at: Mapped[Optional[dt.datetime]]
    push_state: Mapped[str] = mapped_column(String(10), default="waiting")
    push_attempts: Mapped[int] = mapped_column(Integer, default=0)


class PushSubscription(Base):
    """A phone or browser that agreed to receive notifications."""
    __tablename__ = "push_subscriptions"
    id: Mapped[uuid.UUID] = pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    endpoint: Mapped[str] = mapped_column(Text, unique=True)
    keys: Mapped[dict[str, Any]]
    created_at: Mapped[dt.datetime] = created()


class AuditEntry(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    at: Mapped[dt.datetime] = created()
    user_id: Mapped[Optional[uuid.UUID]]
    action: Mapped[str] = mapped_column(String(40))
    claim_id: Mapped[Optional[uuid.UUID]] = mapped_column(index=True)
    details: Mapped[dict[str, Any]] = mapped_column(default=dict)
