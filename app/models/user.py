# User model: user ID, phone, balance, participation history, pass/fail stats.

# Both:

# Pydantic schemas (for APIs)

# DB schema (for persistence)

from pydantic import BaseModel
from typing import List, Dict
from datetime import datetime
import sqlalchemy as sa
from sqlalchemy.ext.declarative import declarative_base

# Pydantic schema
class ParticipationHistory(BaseModel):
    event_id: str
    event_date: datetime
    status: str
    performance_score: float

class UserStats(BaseModel):
    total_participations: int
    pass_count: int 
    fail_count: int
    avg_performance: float

class User(BaseModel):
    id: str
    phone: str
    balance: float
    participation_history: List[ParticipationHistory]
    stats: UserStats
    
# SQLAlchemy models
Base = declarative_base()

class UserDB(Base):
    __tablename__ = "users"
    
    id = sa.Column(sa.String, primary_key=True)
    phone = sa.Column(sa.String, nullable=False)
    balance = sa.Column(sa.Float, default=0.0)
    
class ParticipationHistoryDB(Base):
    __tablename__ = "participation_history"
    
    id = sa.Column(sa.Integer, primary_key=True, autoincrement=True)
    user_id = sa.Column(sa.String, sa.ForeignKey("users.id"))
    event_id = sa.Column(sa.String, nullable=False)
    event_date = sa.Column(sa.DateTime, nullable=False)
    status = sa.Column(sa.String, nullable=False)
    performance_score = sa.Column(sa.Float)

class UserStatsDB(Base):
    __tablename__ = "user_stats"
    
    user_id = sa.Column(sa.String, sa.ForeignKey("users.id"), primary_key=True)
    total_participations = sa.Column(sa.Integer, default=0)
    pass_count = sa.Column(sa.Integer, default=0)
    fail_count = sa.Column(sa.Integer, default=0) 
    avg_performance = sa.Column(sa.Float, default=0.0)