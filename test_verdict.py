import asyncio
import os
from app.verdict import generate_verdict
from app.database import AsyncSessionLocal
from app.models import Debate, PersonaResponse
from sqlalchemy import select

async def main():
    print("Testing verdict generation...")
    # Find the latest completed debate
    async with AsyncSessionLocal() as session:
        stmt = select(Debate).order_by(Debate.created_at.desc()).limit(1)
        result = await session.execute(stmt)
        debate = result.scalar_one_or_none()
        
        if not debate:
            print("No debates found in the database. Run a debate first!")
            return
            
        print(f"Found debate ID: {debate.id}")
        print(f"Prompt: {debate.prompt}")
        print(f"Status: {debate.status}")
        
        # Get all responses
        resp_stmt = select(PersonaResponse).where(PersonaResponse.debate_id == debate.id)
        resp_result = await session.execute(resp_stmt)
        responses = resp_result.scalars().all()
        
        print(f"Number of responses found: {len(responses)}")
        
        all_responses = {}
        for r in responses:
            all_responses.setdefault(r.persona, []).append(r.response)
            
        # Try generating verdict
        try:
            print("Calling generate_verdict...")
            verdict = await generate_verdict(debate.prompt, all_responses, debate.intensity)
            print("Verdict generated successfully!")
            print("Result:")
            import pprint
            pprint.pprint(verdict)
        except Exception as e:
            print(f"Exception during generate_verdict: {str(e)}")
            import traceback
            traceback.print_exc()

if __name__ == "__main__":
    asyncio.run(main())
