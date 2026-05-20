"""
RedTeam Debate Router
Handles debate creation, SSE debate streaming, debate retrieval, and verdict generation.
"""

import json
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update, func
from typing import List

from ..database import get_db
from ..models import Debate, PersonaResponse
from ..schemas import DebateCreate, DebateResponse, VerdictOut, PersonaResponseOut, ChallengeRequest, ChallengeResponse
from ..debate_engine import run_debate, run_challenge_generation
from ..verdict import generate_verdict


router = APIRouter(prefix="/debates", tags=["debates"])

@router.post("", response_model=DebateResponse)
async def create_debate(data: DebateCreate, db: AsyncSession = Depends(get_db)):
    """Create a new debate with a pending status."""
    # Validate persona keys
    from ..personas import PERSONAS
    for p in data.personas:
        if p.value not in PERSONAS:
            raise HTTPException(status_code=400, detail=f"Invalid persona: {p.value}")

    new_debate = Debate(
        prompt=data.prompt,
        intensity=data.intensity.value,
        personas=json.dumps([p.value for p in data.personas]),
        status="pending"
    )
    db.add(new_debate)
    await db.commit()
    await db.refresh(new_debate)
    
    return DebateResponse(
        id=new_debate.id,
        prompt=new_debate.prompt,
        intensity=new_debate.intensity,
        personas=json.loads(new_debate.personas),
        status=new_debate.status,
        created_at=str(new_debate.created_at)
    )

@router.get("/{debate_id}", response_model=DebateResponse)
async def get_debate(debate_id: str, db: AsyncSession = Depends(get_db)):
    """Retrieve metadata about a debate."""
    stmt = select(Debate).where(Debate.id == debate_id)
    result = await db.execute(stmt)
    debate = result.scalar_one_or_none()
    
    if not debate:
        raise HTTPException(status_code=404, detail="Debate not found")
        
    return DebateResponse(
        id=debate.id,
        prompt=debate.prompt,
        intensity=debate.intensity,
        personas=json.loads(debate.personas),
        status=debate.status,
        created_at=str(debate.created_at)
    )

@router.get("/{debate_id}/responses", response_model=List[PersonaResponseOut])
async def get_debate_responses(debate_id: str, db: AsyncSession = Depends(get_db)):
    """Get all saved responses for a debate."""
    stmt = select(PersonaResponse).where(PersonaResponse.debate_id == debate_id).order_by(PersonaResponse.round_number, PersonaResponse.created_at)
    result = await db.execute(stmt)
    responses = result.scalars().all()
    
    return [
        PersonaResponseOut(
            persona=r.persona,
            round_number=r.round_number,
            response=r.response
        ) for r in responses
    ]

@router.get("/{debate_id}/stream")
async def stream_debate(debate_id: str, db: AsyncSession = Depends(get_db)):
    """
    Server-Sent Events (SSE) streaming endpoint for a debate.
    If the debate is pending, it triggers the AI streaming debate engine.
    If already completed, it replays the saved database records in an SSE-compatible flow.
    """
    stmt = select(Debate).where(Debate.id == debate_id)
    result = await db.execute(stmt)
    debate = result.scalar_one_or_none()
    
    if not debate:
        raise HTTPException(status_code=404, detail="Debate not found")

    if debate.status == "completed":
        # Stream the saved database records to mimic streaming
        async def replay_generator():
            from ..personas import PERSONAS
            resp_stmt = select(PersonaResponse).where(PersonaResponse.debate_id == debate_id).order_by(PersonaResponse.round_number, PersonaResponse.created_at)
            resp_result = await db.execute(resp_stmt)
            saved_responses = resp_result.scalars().all()
            
            current_round = 0
            for r in saved_responses:
                # Signal round start if it's a new round
                if r.round_number > current_round:
                    current_round = r.round_number
                    if current_round == 1:
                        round_title = "Opening Salvo"
                    elif current_round == 2:
                        round_title = "Cross-Fire"
                    elif current_round == 3:
                        round_title = "Final Verdict"
                    else:
                        round_title = f"Challenge Round {current_round - 3}"
                    yield f"data: {json.dumps({'type': 'round_start', 'round': current_round, 'title': round_title})}\n\n"
                
                # Signal persona start
                if r.persona == "user":
                    persona_info = {"name": "You (Creator)", "emoji": "👤"}
                else:
                    persona_info = PERSONAS.get(r.persona, {"name": r.persona, "emoji": "👤"})
                yield f"data: {json.dumps({'type': 'persona_start', 'persona': r.persona, 'name': persona_info['name'], 'emoji': persona_info['emoji'], 'round': r.round_number})}\n\n"
                
                # Split content into sentences/chunks to simulate streaming
                chunks = r.response.split(". ")
                for index, chunk in enumerate(chunks):
                    ending = ". " if index < len(chunks) - 1 else ""
                    yield f"data: {json.dumps({'type': 'chunk', 'persona': r.persona, 'text': chunk + ending, 'round': r.round_number})}\n\n"
                
                # Signal persona end
                yield f"data: {json.dumps({'type': 'persona_end', 'persona': r.persona, 'round': r.round_number})}\n\n"
            
            yield f"data: {json.dumps({'type': 'debate_end'})}\n\n"

        return StreamingResponse(replay_generator(), media_type="text/event-stream")


    # If pending, change status to debating and run the live engine
    await db.execute(
        update(Debate).where(Debate.id == debate_id).values(status="debating")
    )
    await db.commit()

    persona_keys = json.loads(debate.personas)
    
    return StreamingResponse(
        run_debate(debate.id, debate.prompt, persona_keys, debate.intensity),
        media_type="text/event-stream"
    )

@router.get("/{debate_id}/verdict", response_model=VerdictOut)
async def get_verdict(debate_id: str, force: bool = False, db: AsyncSession = Depends(get_db)):
    """
    Retrieve or generate the strategic verdict for a completed debate.
    Support for forcing regeneration after new challenge rounds.
    """
    stmt = select(Debate).where(Debate.id == debate_id)
    result = await db.execute(stmt)
    debate = result.scalar_one_or_none()
    
    if not debate:
        raise HTTPException(status_code=404, detail="Debate not found")

    if debate.status != "completed":
        raise HTTPException(status_code=400, detail="Cannot generate verdict for an incomplete debate")

    if debate.verdict and not force:
        try:
            return json.loads(debate.verdict)
        except Exception:
            pass  # Fall through to regenerate if JSON is corrupted

    # Fetch all debate responses
    resp_stmt = select(PersonaResponse).where(PersonaResponse.debate_id == debate_id)
    resp_result = await db.execute(resp_stmt)
    responses = resp_result.scalars().all()

    # Check if there are any challenge rounds (round_number >= 4)
    has_challenges = any(r.round_number >= 4 for r in responses)
    
    if has_challenges:
        # Pass as chronological list of responses
        all_responses = [
            {
                "persona": r.persona,
                "round_number": r.round_number,
                "response": r.response
            } for r in responses
        ]
    else:
        # Pass as traditional grouped dict
        all_responses = {}
        for r in responses:
            all_responses.setdefault(r.persona, []).append(r.response)
    
    # Generate structured verdict using Gemini
    verdict_data = await generate_verdict(debate.prompt, all_responses, debate.intensity)

    # Save to database
    await db.execute(
        update(Debate).where(Debate.id == debate_id).values(verdict=json.dumps(verdict_data))
    )
    await db.commit()

    return verdict_data


@router.post("/{debate_id}/challenge", response_model=ChallengeResponse)
async def post_challenge(debate_id: str, data: ChallengeRequest, db: AsyncSession = Depends(get_db)):
    """
    Save a user challenge message to the database under the next round number.
    """
    stmt = select(Debate).where(Debate.id == debate_id)
    result = await db.execute(stmt)
    debate = result.scalar_one_or_none()
    if not debate:
        raise HTTPException(status_code=404, detail="Debate not found")
    
    # Calculate next round number (must be >= 4 since rounds 1-3 are the initial debate)
    round_stmt = select(func.max(PersonaResponse.round_number)).where(PersonaResponse.debate_id == debate_id)
    round_result = await db.execute(round_stmt)
    max_round = round_result.scalar() or 3
    next_round = max(max_round + 1, 4)
    
    # Save the user's challenge
    user_response = PersonaResponse(
        debate_id=debate_id,
        persona="user",
        round_number=next_round,
        response=data.message
    )
    db.add(user_response)
    await db.commit()
    
    return ChallengeResponse(round=next_round, status="success")


@router.get("/{debate_id}/challenge/stream")
async def stream_challenge(debate_id: str, round: int, db: AsyncSession = Depends(get_db)):
    """
    SSE streaming endpoint for a specific challenge round.
    Generates real-time in-character rebuttals from all active personas.
    """
    stmt = select(Debate).where(Debate.id == debate_id)
    result = await db.execute(stmt)
    debate = result.scalar_one_or_none()
    if not debate:
        raise HTTPException(status_code=404, detail="Debate not found")
        
    # Fetch the user's challenge for this specific round
    user_stmt = select(PersonaResponse).where(
        PersonaResponse.debate_id == debate_id,
        PersonaResponse.persona == "user",
        PersonaResponse.round_number == round
    )
    user_result = await db.execute(user_stmt)
    user_msg = user_result.scalar_one_or_none()
    if not user_msg:
        raise HTTPException(status_code=400, detail="User challenge message not found for this round")
        
    # Fetch all previous responses for context
    history_stmt = select(PersonaResponse).where(
        PersonaResponse.debate_id == debate_id,
        PersonaResponse.round_number < round
    ).order_by(PersonaResponse.round_number, PersonaResponse.created_at)
    history_result = await db.execute(history_stmt)
    history = history_result.scalars().all()
    
    history_list = [
        {
            "persona": r.persona,
            "round_number": r.round_number,
            "response": r.response
        } for r in history
    ]
    
    persona_keys = json.loads(debate.personas)
    
    return StreamingResponse(
        run_challenge_generation(
            debate_id=debate_id,
            prompt=debate.prompt,
            persona_keys=persona_keys,
            intensity=debate.intensity,
            round_num=round,
            latest_user_message=user_msg.response,
            history=history_list
        ),
        media_type="text/event-stream"
    )

