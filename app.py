import os
import uuid
import json
from fastapi import FastAPI, HTTPException, Request
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from typing import Optional

# Import existing core modules from your project
from llm_groq import analyze_review_tone
from tts_kokoro import synthesize_speech
from tone_config import load_config

app = FastAPI(
    title="Tone-Aware Review Voice Agent v2",
    description="Backend API for Shaadi-Sahulat review tone analysis and voice synthesis",
    version="2.0.0"
)

# Enable CORS for local FYP frontend/backend integration
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Create outputs folder if it doesn't exist
OUTPUT_DIR = os.path.abspath("outputs")
os.makedirs(OUTPUT_DIR, exist_ok=True)

# Mount outputs directory to serve WAV files at /static/voices/
app.mount("/static/voices", StaticFiles(directory=OUTPUT_DIR), name="static_voices")


# Request/Response Schemas
class AnalyzeRequest(BaseModel):
    text: str = Field(..., example="The delivery was late and the item arrived damaged.")
    rating: int = Field(..., ge=1, le=5, example=2)


class SynthesizeRequest(BaseModel):
    text: str = Field(..., example="The delivery was late and the item arrived damaged.")
    rating: int = Field(..., ge=1, le=5, example=2)
    agent: str = Field(..., example="en_male", description="Voice agent: en_male, en_female, hi_male, hi_female")
    buyer_id: Optional[str] = Field("BUYER_DEFAULT", example="BUY-001")
    product_id: Optional[str] = Field("PROD_DEFAULT", example="PRD-101")
    order_id: Optional[str] = Field("ORD_DEFAULT", example="ORD-2026-001")


@app.get("/")
def root():
    return {
        "status": "online",
        "service": "Tone-Aware Review Voice Agent v2",
        "endpoints": ["/health", "/analyze", "/synthesize"]
    }


@app.get("/health")
def health_check():
    return {"status": "ok", "groq_key_set": bool(os.getenv("GROQ_API_KEY"))}


@app.post("/analyze")
async def analyze(body: AnalyzeRequest):
    """
    Analyzes review text and star rating to extract emotional tone and metadata.
    """
    try:
        analysis_result = analyze_review_tone(text=body.text, rating=body.rating)
        return {
            "status": "success",
            "analysis": analysis_result
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Tone analysis failed: {str(e)}")


@app.post("/synthesize")
async def synthesize(request: Request, body: SynthesizeRequest):
    """
    Analyzes tone, generates audio with Kokoro TTS, saves the file with 
    structured naming, and returns the audio URL and voice metadata.
    """
    try:
        # Validate agent
        valid_agents = ["en_male", "en_female", "hi_male", "hi_female"]
        if body.agent not in valid_agents:
            raise HTTPException(
                status_code=400, 
                detail=f"Invalid agent '{body.agent}'. Must be one of {valid_agents}"
            )

        # 1. Perform tone analysis via Groq
        tone_data = analyze_review_tone(text=body.text, rating=body.rating)

        # 2. Build structured audio filename: buyer_product_agent_hash.wav
        unique_hash = str(uuid.uuid4())[:8]
        clean_buyer = "".join(c for c in body.buyer_id if c.isalnum() or c in "-_")
        clean_prod = "".join(c for c in body.product_id if c.isalnum() or c in "-_")
        file_name = f"{clean_buyer}_{clean_prod}_{body.agent}_{unique_hash}.wav"
        output_file_path = os.path.join(OUTPUT_DIR, file_name)

        # 3. Synthesize speech using Kokoro TTS
        synthesize_speech(
            text=body.text,
            agent=body.agent,
            output_path=output_file_path,
            tone_data=tone_data
        )

        # 4. Generate absolute public URL for static audio access
        base_url = str(request.base_url).rstrip("/")
        audio_url = f"{base_url}/static/voices/{file_name}"

        # 5. Voice metadata payload for Shaadi-Sahulat Review DB
        voice_metadata = {
            "buyer_id": body.buyer_id,
            "product_id": body.product_id,
            "order_id": body.order_id,
            "agent": body.agent,
            "voice_file": file_name,
            "rating": body.rating,
            "detected_tone": tone_data.get("tone", "neutral")
        }

        return {
            "status": "success",
            "audio_url": audio_url,
            "voice_metadata": voice_metadata
        }

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Voice synthesis failed: {str(e)}")