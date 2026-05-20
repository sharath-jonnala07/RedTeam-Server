"""
RedTeam Debate Engine
Orchestrates the 3-round AI-persona debate and streams responses in real-time.
"""

import json
import os
import asyncio
from typing import AsyncGenerator
from google import genai
from google.genai import errors

from .personas import get_persona_prompt, get_cross_examination_prompt, get_final_position_prompt, PERSONAS
from .database import AsyncSessionLocal
from .models import Debate, PersonaResponse
from sqlalchemy import update

from dotenv import load_dotenv

# Ensure environment variables are loaded
load_dotenv()

# Initialize Gemini Client (uses GEMINI_API_KEY environment variable)
client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))
MODEL = "gemini-2.5-flash"

async def run_debate(debate_id: str, prompt: str, persona_keys: list[str], intensity: str) -> AsyncGenerator[str, None]:
    """
    Orchestrate a 3-round debate.
    Yields JSON string lines for SSE (each line prefixed with 'data: ' and followed by double newlines).
    """
    all_responses = {}  # {persona_key: [round1_response, round2_response, ...]}
    
    try:
        # ----------------------------------------------------
        # Round 1: Opening Salvo (Initial Critiques)
        # ----------------------------------------------------
        yield f"data: {json.dumps({'type': 'round_start', 'round': 1, 'title': 'Opening Salvo'})}\n\n"
        await asyncio.sleep(0.5)  # Slight buffer for frontend transition
        
        for persona_key in persona_keys:
            if persona_key not in PERSONAS:
                continue
                
            persona_info = PERSONAS[persona_key]
            yield f"data: {json.dumps({'type': 'persona_start', 'persona': persona_key, 'name': persona_info['name'], 'emoji': persona_info['emoji'], 'round': 1})}\n\n"
            
            system_prompt = get_persona_prompt(persona_key, intensity, prompt)
            full_response = ""
            
            try:
                async for chunk_text in stream_gemini(system_prompt):
                    full_response += chunk_text
                    yield f"data: {json.dumps({'type': 'chunk', 'persona': persona_key, 'text': chunk_text, 'round': 1})}\n\n"
            except Exception as e:
                error_msg = f"Gemini Error during Round 1 for {persona_info['name']}: {str(e)}"
                yield f"data: {json.dumps({'type': 'error', 'message': error_msg})}\n\n"
                full_response += f"\n[Critique interrupted due to system error: {str(e)}]"
            
            yield f"data: {json.dumps({'type': 'persona_end', 'persona': persona_key, 'round': 1})}\n\n"
            all_responses.setdefault(persona_key, []).append(full_response)
            
            # Save to Database
            await save_response(debate_id, persona_key, 1, full_response)
            await asyncio.sleep(0.5)

        # ----------------------------------------------------
        # Round 2: Cross-Fire (Cross-Examination)
        # ----------------------------------------------------
        yield f"data: {json.dumps({'type': 'round_start', 'round': 2, 'title': 'Cross-Fire'})}\n\n"
        await asyncio.sleep(0.5)
        
        previous_critiques = {k: v[0] for k, v in all_responses.items()}
        for persona_key in persona_keys:
            if persona_key not in PERSONAS:
                continue
                
            persona_info = PERSONAS[persona_key]
            yield f"data: {json.dumps({'type': 'persona_start', 'persona': persona_key, 'name': persona_info['name'], 'emoji': persona_info['emoji'], 'round': 2})}\n\n"
            
            system_prompt = get_cross_examination_prompt(persona_key, intensity, prompt, previous_critiques)
            full_response = ""
            
            try:
                async for chunk_text in stream_gemini(system_prompt):
                    full_response += chunk_text
                    yield f"data: {json.dumps({'type': 'chunk', 'persona': persona_key, 'text': chunk_text, 'round': 2})}\n\n"
            except Exception as e:
                error_msg = f"Gemini Error during Round 2 for {persona_info['name']}: {str(e)}"
                yield f"data: {json.dumps({'type': 'error', 'message': error_msg})}\n\n"
                full_response += f"\n[Response interrupted due to system error: {str(e)}]"
                
            yield f"data: {json.dumps({'type': 'persona_end', 'persona': persona_key, 'round': 2})}\n\n"
            all_responses[persona_key].append(full_response)
            
            # Save to Database
            await save_response(debate_id, persona_key, 2, full_response)
            await asyncio.sleep(0.5)

        # ----------------------------------------------------
        # Round 3: Final Positions
        # ----------------------------------------------------
        yield f"data: {json.dumps({'type': 'round_start', 'round': 3, 'title': 'Final Verdict'})}\n\n"
        await asyncio.sleep(0.5)
        
        for persona_key in persona_keys:
            if persona_key not in PERSONAS:
                continue
                
            persona_info = PERSONAS[persona_key]
            yield f"data: {json.dumps({'type': 'persona_start', 'persona': persona_key, 'name': persona_info['name'], 'emoji': persona_info['emoji'], 'round': 3})}\n\n"
            
            system_prompt = get_final_position_prompt(persona_key, intensity, prompt, all_responses)
            full_response = ""
            
            try:
                async for chunk_text in stream_gemini(system_prompt):
                    full_response += chunk_text
                    yield f"data: {json.dumps({'type': 'chunk', 'persona': persona_key, 'text': chunk_text, 'round': 3})}\n\n"
            except Exception as e:
                error_msg = f"Gemini Error during Round 3 for {persona_info['name']}: {str(e)}"
                yield f"data: {json.dumps({'type': 'error', 'message': error_msg})}\n\n"
                full_response += f"\n[Final statement interrupted due to system error: {str(e)}]"
                
            yield f"data: {json.dumps({'type': 'persona_end', 'persona': persona_key, 'round': 3})}\n\n"
            all_responses[persona_key].append(full_response)
            
            # Save to Database
            await save_response(debate_id, persona_key, 3, full_response)
            await asyncio.sleep(0.5)

        # Update debate status in DB to completed
        async with AsyncSessionLocal() as session:
            await session.execute(
                update(Debate).where(Debate.id == debate_id).values(status="completed")
            )
            await session.commit()
            
        yield f"data: {json.dumps({'type': 'debate_end'})}\n\n"

    except Exception as e:
        yield f"data: {json.dumps({'type': 'error', 'message': f'Debate failed: {str(e)}'})}\n\n"


async def stream_gemini(prompt: str) -> AsyncGenerator[str, None]:
    """
    Stream responses asynchronously from Gemini.
    """
    try:
        response = await client.aio.models.generate_content_stream(
            model=MODEL,
            contents=prompt,
        )
        async for chunk in response:
            if chunk.text:
                yield chunk.text
    except errors.APIError as e:
        raise RuntimeError(f"Gemini API rate limit or service error: {e.message}")
    except Exception as e:
        raise RuntimeError(f"Unexpected error streaming Gemini: {str(e)}")


async def save_response(debate_id: str, persona: str, round_num: int, response: str):
    """Save a single round critique response to the database."""
    async with AsyncSessionLocal() as session:
        pr = PersonaResponse(
            debate_id=debate_id,
            persona=persona,
            round_number=round_num,
            response=response
        )
        session.add(pr)
        await session.commit()


async def run_challenge_generation(
    debate_id: str,
    prompt: str,
    persona_keys: list[str],
    intensity: str,
    round_num: int,
    latest_user_message: str,
    history: list
) -> AsyncGenerator[str, None]:
    """
    Generate replies from all active personas responding to the user's challenge.
    Streams the results in real-time.
    """
    from .personas import get_challenge_response_prompt, PERSONAS
    
    try:
        # Send round_start to client
        yield f"data: {json.dumps({'type': 'round_start', 'round': round_num, 'title': f'Challenge Response (Round {round_num - 3})'})}\n\n"
        await asyncio.sleep(0.5)
        
        for persona_key in persona_keys:
            if persona_key not in PERSONAS:
                continue
                
            persona_info = PERSONAS[persona_key]
            yield f"data: {json.dumps({'type': 'persona_start', 'persona': persona_key, 'name': persona_info['name'], 'emoji': persona_info['emoji'], 'round': round_num})}\n\n"
            
            system_prompt = get_challenge_response_prompt(persona_key, intensity, prompt, history, latest_user_message)
            full_response = ""
            
            try:
                async for chunk_text in stream_gemini(system_prompt):
                    full_response += chunk_text
                    yield f"data: {json.dumps({'type': 'chunk', 'persona': persona_key, 'text': chunk_text, 'round': round_num})}\n\n"
            except Exception as e:
                error_msg = f"Gemini Error during Challenge Response for {persona_info['name']}: {str(e)}"
                yield f"data: {json.dumps({'type': 'error', 'message': error_msg})}\n\n"
                full_response += f"\n[Critique interrupted due to system error: {str(e)}]"
            
            yield f"data: {json.dumps({'type': 'persona_end', 'persona': persona_key, 'round': round_num})}\n\n"
            
            # Save to Database
            await save_response(debate_id, persona_key, round_num, full_response)
            
            # Append this persona response to history list so subsequent personas in the same round are aware of it!
            history.append({
                "persona": persona_key,
                "round_number": round_num,
                "response": full_response
            })
            
            await asyncio.sleep(0.5)
            
        yield f"data: {json.dumps({'type': 'debate_end'})}\n\n"
        
    except Exception as e:
        yield f"data: {json.dumps({'type': 'error', 'message': f'Challenge streaming failed: {str(e)}'})}\n\n"

