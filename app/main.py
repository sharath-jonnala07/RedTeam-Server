"""
RedTeam FastAPI App Entrypoint
Sets up routes, CORS, lifespan database initialization, and server parameters.
"""

import os
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .database import engine, init_db
from .routes.debates import router as debates_router

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Lifespan event handler to initialize the database tables on startup."""
    await init_db(engine)
    yield
    await engine.dispose()

app = FastAPI(
    title="RedTeam API",
    description="AI-Powered Adversarial Thinking System Backend",
    version="1.0.0",
    lifespan=lifespan
)

# CORS Configuration
# Allow local Next.js frontend to communicate with local FastAPI server
origins = [
    "http://localhost:3000",
    "http://127.0.0.1:3000",
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Register routes
app.include_router(debates_router, prefix="/api")

@app.get("/api/health")
async def health_check():
    """Simple health check endpoint."""
    return {"status": "healthy", "service": "RedTeam API"}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)
