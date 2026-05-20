from pydantic import BaseModel
from typing import List, Optional
from enum import Enum


class IntensityMode(str, Enum):
    friendly = "friendly"
    brutal = "brutal"
    investor_meeting = "investor_meeting"
    twitter_roast = "twitter_roast"
    yc_interview = "yc_interview"


class PersonaType(str, Enum):
    yc_partner = "yc_partner"
    angry_customer = "angry_customer"
    competitor_ceo = "competitor_ceo"
    staff_engineer = "staff_engineer"
    security_expert = "security_expert"
    cfo = "cfo"
    skeptical_user = "skeptical_user"


class DebateCreate(BaseModel):
    prompt: str
    personas: List[PersonaType]
    intensity: IntensityMode = IntensityMode.brutal


class DebateResponse(BaseModel):
    id: str
    prompt: str
    intensity: str
    personas: List[str]
    status: str
    created_at: str


class PersonaResponseOut(BaseModel):
    persona: str
    round_number: int
    response: str


class RiskDimension(BaseModel):
    name: str
    score: int  # 0-100
    explanation: str


class VerdictOut(BaseModel):
    biggest_risk: str
    strongest_moat: str
    missing_assumptions: List[str]
    confidence_score: int  # 0-100
    risk_breakdown: List[RiskDimension]
    next_validation_step: str
    consensus_collapse: Optional[str] = None


class ChallengeRequest(BaseModel):
    message: str


class ChallengeResponse(BaseModel):
    round: int
    status: str

