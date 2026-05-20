import uuid
from datetime import datetime
from sqlalchemy import Column, String, Text, DateTime, ForeignKey, Integer
from sqlalchemy.sql import func
from .database import Base


class Debate(Base):
    __tablename__ = "debates"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    prompt = Column(Text, nullable=False)
    intensity = Column(String, nullable=False, default="brutal")
    personas = Column(Text, nullable=False)  # JSON string list of persona keys
    status = Column(String, nullable=False, default="pending")  # pending, debating, completed
    verdict = Column(Text, nullable=True)  # JSON string of verdict
    created_at = Column(DateTime, server_default=func.now())


class PersonaResponse(Base):
    __tablename__ = "persona_responses"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    debate_id = Column(String, ForeignKey("debates.id"), nullable=False, index=True)
    persona = Column(String, nullable=False)
    round_number = Column(Integer, nullable=False)
    response = Column(Text, nullable=False)
    created_at = Column(DateTime, server_default=func.now())
