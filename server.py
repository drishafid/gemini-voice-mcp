import os
import base64
import io
import wave
import hmac

from contextlib import asynccontextmanager
from dotenv import load_dotenv
from google import genai
from google.genai import types
from mcp.server.fastmcp import FastMCP
from starlette.responses import Response
from fastapi import FastAPI

load_dotenv()

# MCP configuration
mcp = FastMCP(
    "Gemini Voiceover",
    host="0.0.0.0",
    port=int(os.getenv("PORT", "8000")),
    stateless_http=True,
    json_response=True,
    streamable_http_path="/mcp"
)


# Gemini voice generation tool
@mcp.tool()
def generate_voiceover(
    text: str,
    voice: str = "Kore",
    style: str = "Warm, natural narration"
) -> dict:
    """Generate a WAV voiceover using Google Gemini TTS."""

    if not text.strip() or len(text) > 1500:
        raise ValueError(
            "Provide 1-1500 characters of narration."
        )

    client = genai.Client(
        api_key=os.environ["GEMINI_API_KEY"]
    )

    response = client.models.generate_content(
        model=os.getenv(
            "GEMINI_TTS_MODEL",
            "gemini-2.5-flash-preview-tts"
        ),
        contents=(
            f"Speak in this style: {style}\n"
            f"Read the following narration verbatim:\n{text}"
        ),
        config=types.GenerateContentConfig(
            response_modalities=["AUDIO"],
            speech_config=types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(
                        voice_name=voice
                    )
                )
            )
        )
    )

    pcm = next(
        (
            part.inline_data.data
            for candidate in response.candidates or []
            if candidate.content
            for part in candidate.content.parts or []
            if part.inline_data and part.inline_data.data
        ),
        None
    )

    if not pcm:
        raise RuntimeError("Gemini returned no audio.")

    buffer = io.BytesIO()

    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(24000)
        wav.writeframes(pcm)

    return {
        "mime_type": "audio/wav",
        "audio_base64": base64.b64encode(
            buffer.getvalue()
        ).decode("ascii")
    }


# Authentication middleware
class BearerGuard:

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):

        if scope["type"] == "http":

            token = os.getenv("MCP_TOKEN", "")

            supplied = dict(
                scope.get("headers", [])
            ).get(b"authorization", b"")

            expected = f"Bearer {token}".encode()

            if not token or not hmac.compare_digest(
                supplied, expected
            ):
                await Response(
                    "Unauthorized",
                    status_code=401,
                    headers={
                        "WWW-Authenticate": "Bearer",
                        "Cache-Control": "no-store"
                    }
                )(scope, receive, send)

                return

        await self.app(scope, receive, send)


# Initialize MCP application
mcp_app = mcp.streamable_http_app()


# MCP lifecycle management
@asynccontextmanager
async def lifespan(app: FastAPI):

    async with mcp.session_manager.run():
        yield


# FastAPI application
app = FastAPI(
    title="Gemini Voice MCP",
    version="1.0.0",
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
    openapi_url=None
)


# Public health check
@app.get("/")
async def health():
    return {
        "status": "online",
        "service": "Gemini Voice MCP",
        "endpoint": "/mcp",
        "authentication": "Bearer token required"
    }


# Mount protected MCP server
app.mount("/", BearerGuard(mcp_app))