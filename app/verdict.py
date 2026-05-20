"""
RedTeam Verdict Generator
Analyzes all debate responses and produces a structured strategic verdict using Gemini.
"""

import json
import os
from google import genai

from dotenv import load_dotenv
from .personas import PERSONAS

# Ensure environment variables are loaded
load_dotenv()

client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))
MODEL = "gemini-2.5-flash"


async def generate_verdict(prompt: str, all_responses: dict | list, intensity: str) -> dict:
    """
    Generate a structured verdict from debate responses.
    
    Args:
        prompt: The original user idea/plan
        all_responses: Dict of {persona_key: [round1_response, round2_response, ...]} OR List of dicts representing responses
        intensity: The debate intensity mode
    
    Returns:
        Structured verdict dict with risk scores and analysis
    """
    # Build context from all responses
    debate_summary = f"ORIGINAL IDEA:\n{prompt}\n\nDEBATE INTENSITY: {intensity.upper()}\n\n"
    
    if isinstance(all_responses, list):
        # Chronological format for challenges
        debate_summary += "=== DEBATE & CHALLENGE CONVERSATION LOG ===\n"
        # Sort by round number and then by persona (user first, then others)
        sorted_responses = sorted(all_responses, key=lambda x: (x["round_number"], 0 if x["persona"] == "user" else 1))
        
        current_round = 0
        for r in sorted_responses:
            if r["round_number"] > current_round:
                current_round = r["round_number"]
                if current_round <= 3:
                    title = f"Round {current_round}"
                else:
                    title = f"Challenge Round {current_round - 3}"
                debate_summary += f"\n--- {title} ---\n"
            
            p_key = r["persona"]
            content = r["response"]
            if p_key == "user":
                debate_summary += f"[User / Creator]: {content}\n\n"
            else:
                p_info = PERSONAS.get(p_key, {"name": p_key, "role": "Critic"})
                debate_summary += f"[{p_info['name']} ({p_info['role']})]: {content}\n\n"
    else:
        # Default group-by-persona format for initial verdict
        for persona_key, responses in all_responses.items():
            persona_info = PERSONAS.get(persona_key, {})
            name = persona_info.get("name", persona_key)
            role = persona_info.get("role", "Unknown")
            debate_summary += f"=== {name} ({role}) ===\n"
            for i, resp in enumerate(responses, 1):
                debate_summary += f"Round {i}: {resp}\n\n"


    verdict_prompt = f"""You are a strategic analysis engine. You've just observed an intense adversarial debate about an idea.

Here is the full debate:

{debate_summary}

Analyze the entire debate and produce a JSON verdict with EXACTLY this structure.
Output ONLY valid JSON — no markdown, no code fences, no explanation text before or after.

{{
    "biggest_risk": "The single most dangerous assumption or risk identified. Be specific and actionable. 2-3 sentences max.",
    "strongest_moat": "The most defensible aspect of the idea, if any. Be honest — if there's no moat, say so. 2-3 sentences max.",
    "missing_assumptions": ["Assumption 1 nobody addressed", "Assumption 2 nobody addressed", "Assumption 3 nobody addressed"],
    "confidence_score": 45,
    "risk_breakdown": [
        {{"name": "Execution Risk", "score": 65, "explanation": "One line explanation"}},
        {{"name": "Market Risk", "score": 70, "explanation": "One line explanation"}},
        {{"name": "Technical Risk", "score": 40, "explanation": "One line explanation"}},
        {{"name": "Distribution Risk", "score": 80, "explanation": "One line explanation"}},
        {{"name": "Defensibility", "score": 30, "explanation": "One line explanation"}}
    ],
    "next_validation_step": "The single most important thing to do next to validate or kill this idea. Be concrete and specific.",
    "consensus_collapse": "If personas disagreed significantly on a key point, explain the source of disagreement and the hidden assumption driving it. Set to null if there was general agreement."
}}

SCORING GUIDE:
- confidence_score: 0-100 where 0 = 'this idea is doomed' and 100 = 'bulletproof'
- risk scores: 0-100 where 0 = 'no risk' and 100 = 'extremely high risk'
- Be brutally honest. Do not sugarcoat. The user wants the truth, not encouragement.
- The confidence_score should reflect the overall debate — if experts disagreed heavily, it should be lower.
- consensus_collapse should be null (JSON null, not the string "null") if there was no major disagreement."""

    try:
        response = await client.aio.models.generate_content(
            model=MODEL,
            contents=verdict_prompt,
        )

        text = response.text.strip()
        
        # Remove markdown code fences if present
        if text.startswith("```"):
            # Remove opening fence (with optional language tag)
            text = text.split("\n", 1)[1] if "\n" in text else text[3:]
            # Remove closing fence
            if text.endswith("```"):
                text = text[:-3].strip()

        return json.loads(text)

    except json.JSONDecodeError as e:
        return _fallback_verdict(f"Failed to parse AI verdict: {str(e)}")
    except Exception as e:
        return _fallback_verdict(f"Verdict generation error: {str(e)}")


def _fallback_verdict(error_msg: str) -> dict:
    """Return a structured fallback verdict when generation fails."""
    return {
        "biggest_risk": f"Unable to generate full verdict. {error_msg}",
        "strongest_moat": "Unable to assess — please review the debate transcript directly.",
        "missing_assumptions": ["Verdict generation encountered an error", "Review debate responses manually"],
        "confidence_score": 50,
        "risk_breakdown": [
            {"name": "Execution Risk", "score": 50, "explanation": "Unable to fully assess"},
            {"name": "Market Risk", "score": 50, "explanation": "Unable to fully assess"},
            {"name": "Technical Risk", "score": 50, "explanation": "Unable to fully assess"},
            {"name": "Distribution Risk", "score": 50, "explanation": "Unable to fully assess"},
            {"name": "Defensibility", "score": 50, "explanation": "Unable to fully assess"},
        ],
        "next_validation_step": "Re-run the debate or review individual persona critiques.",
        "consensus_collapse": None,
    }
