# models/database.py - SQLAlchemy Database Models
import uuid
from datetime import datetime
from decimal import Decimal
from sqlalchemy import (
    Column,
    String,
    Integer,
    Boolean,
    DateTime,
    Text,
    ForeignKey,
    Index,
    CheckConstraint,
    UniqueConstraint,
    Numeric,
)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from django.conf import settings
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker

Base = declarative_base()


class Member(Base):
    __tablename__ = "members"

    member_id = Column(String(50), primary_key=True)
    uuid = Column(UUID(as_uuid=True), default=uuid.uuid4, unique=True, nullable=False)

    full_name = Column(String(200), nullable=False)
    aadhaar_hash = Column(String(64), unique=True, nullable=False)
    phone = Column(String(15), nullable=False, index=True)
    email = Column(String(100), index=True)

    bank_account = Column(String(50), nullable=False)
    ifsc_code = Column(String(11), nullable=False)
    upi_id = Column(String(100))

    kyc_verified = Column(Boolean, default=False, nullable=False)
    active_status = Column(Boolean, default=True, nullable=False)

    total_participations = Column(Integer, default=0, nullable=False)
    total_wins = Column(Integer, default=0, nullable=False)
    total_fails = Column(Integer, default=0, nullable=False)

    total_contributed = Column(Numeric(15, 2), default=0, nullable=False)
    total_received = Column(Numeric(15, 2), default=0, nullable=False)
    escrow_balance = Column(Numeric(15, 2), default=0, nullable=False)

    persistence_tier = Column(String(20), default='Bronze', nullable=False)
    persistence_multiplier = Column(Numeric(4, 2), default=1.0, nullable=False)

    join_date = Column(DateTime(timezone=True), default=func.now(), nullable=False)
    last_activity = Column(DateTime(timezone=True), default=func.now())
    created_at = Column(DateTime(timezone=True), default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), default=func.now(), onupdate=func.now())

    participations = relationship("RoundParticipant", back_populates="member")
    prize_unlocks = relationship("PrizeUnlock", back_populates="member")
    escrow_records = relationship("EscrowRecord", back_populates="member")

    __table_args__ = (
        Index('idx_members_active_status', 'active_status'),
        Index('idx_members_persistence_tier', 'persistence_tier'),
        Index('idx_members_join_date', 'join_date'),
        Index('idx_members_total_participations', 'total_participations'),
        CheckConstraint('total_contributed >= 0', name='check_total_contributed_positive'),
        CheckConstraint('total_received >= 0', name='check_total_received_positive'),
    )


class Round(Base):
    __tablename__ = "rounds"

    round_id = Column(Integer, primary_key=True, autoincrement=True)
    round_number = Column(Integer, nullable=False, unique=True)

    contribution_amount = Column(Numeric(10, 2), nullable=False)
    participant_count = Column(Integer, nullable=False)
    total_pool = Column(Numeric(15, 2), nullable=False)

    winner_id = Column(String(50), ForeignKey('members.member_id'))
    winner_payout = Column(Numeric(15, 2))
    escrow_held = Column(Numeric(15, 2))
    dividend_pool = Column(Numeric(15, 2))
    foreman_commission = Column(Numeric(15, 2))

    status = Column(String(20), default='pending', nullable=False)
    start_time = Column(DateTime(timezone=True), nullable=False)
    end_time = Column(DateTime(timezone=True))
    processing_time_ms = Column(Integer)

    selection_method = Column(String(50), default='weighted_deterministic')
    audit_hash = Column(String(64), nullable=False)
    compliance_verified = Column(Boolean, default=False)

    metadata = Column(JSONB)
    created_at = Column(DateTime(timezone=True), default=func.now())

    participants = relationship("RoundParticipant", back_populates="round")
    winner = relationship("Member", foreign_keys=[winner_id])

    __table_args__ = (
        Index('idx_rounds_status', 'status'),
        Index('idx_rounds_start_time', 'start_time'),
        Index('idx_rounds_round_number', 'round_number'),
        Index('idx_rounds_winner_id', 'winner_id'),
    )


class RoundParticipant(Base):
    __tablename__ = "round_participants"

    participant_id = Column(Integer, primary_key=True, autoincrement=True)
    round_id = Column(Integer, ForeignKey('rounds.round_id'), nullable=False)
    member_id = Column(String(50), ForeignKey('members.member_id'), nullable=False)

    contributed = Column(Boolean, default=False, nullable=False)
    contribution_amount = Column(Numeric(10, 2))
    payment_status = Column(String(20), default='pending')
    upi_transaction_id = Column(String(100))

    contribution_weight = Column(Numeric(6, 4))
    fairness_weight = Column(Numeric(6, 4))
    final_weight = Column(Numeric(6, 4))

    is_winner = Column(Boolean, default=False)
    dividend_amount = Column(Numeric(10, 2))

    joined_at = Column(DateTime(timezone=True), default=func.now())
    verified_at = Column(DateTime(timezone=True))

    round = relationship("Round", back_populates="participants")
    member = relationship("Member", back_populates="participations")

    __table_args__ = (
        Index('idx_round_participants_round_member', 'round_id', 'member_id'),
        Index('idx_round_participants_payment_status', 'payment_status'),
        Index('idx_round_participants_is_winner', 'is_winner'),
        UniqueConstraint('round_id', 'member_id', name='uq_round_member'),
    )


class PrizeUnlock(Base):
    __tablename__ = "prize_unlocks"

    unlock_id = Column(Integer, primary_key=True, autoincrement=True)
    member_id = Column(String(50), ForeignKey('members.member_id'), nullable=False)
    round_id = Column(Integer, ForeignKey('rounds.round_id'), nullable=False)

    base_prize = Column(Numeric(15, 2), nullable=False)
    unlock_percentage = Column(Numeric(5, 4), nullable=False)
    immediate_payout = Column(Numeric(15, 2), nullable=False)
    escrow_held = Column(Numeric(15, 2), nullable=False)

    persistence_multiplier = Column(Numeric(4, 2), nullable=False)
    contribution_weight = Column(Numeric(6, 4))
    fairness_weight = Column(Numeric(6, 4))
    final_weight = Column(Numeric(6, 4))

    processed = Column(Boolean, default=False)
    created_at = Column(DateTime(timezone=True), default=func.now())

    member = relationship("Member", back_populates="prize_unlocks")
    round = relationship("Round")

    __table_args__ = (
        Index('idx_prize_unlocks_member_id', 'member_id'),
        Index('idx_prize_unlocks_round_id', 'round_id'),
        Index('idx_prize_unlocks_processed', 'processed'),
    )


class EscrowRecord(Base):
    __tablename__ = "escrow_records"

    escrow_id = Column(Integer, primary_key=True, autoincrement=True)
    member_id = Column(String(50), ForeignKey('members.member_id'), nullable=False)
    source_round_id = Column(Integer, ForeignKey('rounds.round_id'), nullable=False)

    escrow_amount = Column(Numeric(15, 2), nullable=False)
    release_condition = Column(Text)
    release_round = Column(Integer)
    release_date = Column(DateTime(timezone=True))

    status = Column(String(20), default='locked', nullable=False)
    released_amount = Column(Numeric(15, 2), default=0)
    released_at = Column(DateTime(timezone=True))
    created_at = Column(DateTime(timezone=True), default=func.now())

    member = relationship("Member", back_populates="escrow_records")
    source_round = relationship("Round")

    __table_args__ = (
        Index('idx_escrow_records_member_id', 'member_id'),
        Index('idx_escrow_records_status', 'status'),
        Index('idx_escrow_records_release_round', 'release_round'),
    )


class PaymentTransaction(Base):
    __tablename__ = "payment_transactions"

    transaction_id = Column(String(100), primary_key=True)
    member_id = Column(String(50), ForeignKey('members.member_id'), nullable=False)
    round_id = Column(Integer, ForeignKey('rounds.round_id'))

    amount = Column(Numeric(10, 2), nullable=False)
    transaction_type = Column(String(20), nullable=False)  # contribution, payout, dividend
    payment_method = Column(String(20))  # upi, card, wallet

    gateway_transaction_id = Column(String(100))
    gateway_response = Column(JSONB)

    status = Column(String(20), default='pending')  # pending, success, failed, refunded

    created_at = Column(DateTime(timezone=True), default=func.now())
    completed_at = Column(DateTime(timezone=True))

    __table_args__ = (
        Index('idx_payment_transactions_member_id', 'member_id'),
        Index('idx_payment_transactions_status', 'status'),
        Index('idx_payment_transactions_created_at', 'created_at'),
    )


class AuditLog(Base):
    __tablename__ = "audit_logs"

    log_id = Column(Integer, primary_key=True, autoincrement=True)

    event_type = Column(String(50), nullable=False)
    entity_type = Column(String(50), nullable=False)  # member, round, payment
    entity_id = Column(String(100), nullable=False)

    actor_id = Column(String(50))  # member_id or system
    actor_type = Column(String(20), default='member')  # member, system, admin

    event_data = Column(JSONB)
    previous_data = Column(JSONB)

    compliance_category = Column(String(50))  # kyc, financial, regulatory

    ip_address = Column(String(45))
    user_agent = Column(Text)

    created_at = Column(DateTime(timezone=True), default=func.now())

    __table_args__ = (
        Index('idx_audit_logs_event_type', 'event_type'),
        Index('idx_audit_logs_entity_type_id', 'entity_type', 'entity_id'),
        Index('idx_audit_logs_actor_id', 'actor_id'),
        Index('idx_audit_logs_created_at', 'created_at'),
    )


async def get_session() -> AsyncSession:
    """Provide a database session."""
    engine = create_async_engine(settings.database_url, echo=settings.debug, future=True)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with async_session() as session:
        # yield session for use in FastAPI dependency injection        
        yield session
get_engine = lambda: create_engine(settings.database_url, echo=settings.debug, future=True)