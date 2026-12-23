import os
import base64
import io
import wave
import jwt

from contextlib import asynccontextmanager
from dotenv import load_dotenv
from google import genai
from google.genai import types
from jwt import PyJWKClient
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from starlette.responses import JSONResponse
from fastapi import FastAPI

load_dotenv()

# ==========================================
# CONFIGURATION
# ==========================================

BASE_URL = "https://gemini-voice-mcp.vercel.app"

AUTH0_DOMAIN = os.getenv("AUTH0_DOMAIN", "")
AUTH0_DOMAIN = AUTH0_DOMAIN.replace("https://", "").strip("/")

AUTH0_AUDIENCE = os.getenv(
    "AUTH0_AUDIENCE",
    f"{BASE_URL}/mcp"
)

AUTH0_ALLOWED_SUB = os.getenv("AUTH0_ALLOWED_SUB", "")
AUTH0_SCOPE = os.getenv("AUTH0_SCOPE", "voice:generate")

ISSUER = f"https://{AUTH0_DOMAIN}/"

jwks_client = PyJWKClient(
    f"{ISSUER}.well-known/jwks.json"
)

# ==========================================
# MCP SERVER
# ==========================================

mcp = FastMCP(
    "Gemini Voiceover",
    stateless_http=True,
    json_response=True,
    streamable_http_path="/mcp",
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=[
            "gemini-voice-mcp.vercel.app",
            "gemini-voice-mcp.vercel.app:*",
            "127.0.0.1:*",
            "localhost:*"
        ],
        allowed_origins=[
            "https://gemini-voice-mcp.vercel.app",
            "https://chatgpt.com"
        ]
    )
)

# ==========================================
# GEMINI VOICE GENERATION
# ==========================================

@mcp.tool()
def generate_voiceover(
    text: str,
    voice: str = "Kore",
    style: str = "Warm, natural narration"
) -> dict:
    """
    Generate realistic AI voiceover audio using
    Google Gemini TTS. Returns WAV audio in Base64.
    """

    if not text.strip() or len(text) > 1500:
        raise ValueError(
            "Provide between 1 and 1500 characters."
        )

    print("VOICEOVER: Generation started", flush=True)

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
        print("VOICEOVER ERROR: No audio returned", flush=True)
        raise RuntimeError("Gemini returned no audio.")

    buffer = io.BytesIO()

    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(24000)
        wav.writeframes(pcm)

    audio_bytes = buffer.getvalue()

    print("VOICEOVER: Generation successful", flush=True)

    return {
        "status": "success",
        "filename": "voiceover.wav",
        "mime_type": "audio/wav",
        "voice": voice,
        "audio_base64": base64.b64encode(
            audio_bytes
        ).decode("ascii")
    }


# ==========================================
# OAUTH AUTHENTICATION
# ==========================================

class OAuthGuard:

    def __init__(self, app):
        self.app = app

    async def reject(self, scope, receive, send):

        response = JSONResponse(
            {"error": "invalid_token"},
            status_code=401,
            headers={
                "WWW-Authenticate": (
                    'Bearer resource_metadata="'
                    f'{BASE_URL}/.well-known/oauth-protected-resource/mcp'
                    '"'
                ),
                "Cache-Control": "no-store"
            }
        )

        await response(scope, receive, send)

    async def __call__(self, scope, receive, send):

        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        print(
            f"AUTH: Incoming {scope.get('method')} "
            f"{scope.get('path')}",
            flush=True
        )

        headers = dict(scope.get("headers", []))

        authorization = headers.get(
            b"authorization", b""
        ).decode("utf-8", errors="replace")

        # Check server configuration
        if not AUTH0_DOMAIN or not AUTH0_AUDIENCE:
            print(
                "AUTH ERROR: Missing Auth0 configuration",
                flush=True
            )

            await JSONResponse(
                {"error": "server_configuration_error"},
                status_code=500
            )(scope, receive, send)

            return

        # Check Bearer token
        if not authorization.startswith("Bearer "):

            print(
                "AUTH ERROR: Missing Bearer token",
                flush=True
            )

            await self.reject(scope, receive, send)
            return

        token = authorization[7:].strip()

        print("AUTH: Bearer token received", flush=True)

        # Validate JWT
        try:

            signing_key = jwks_client.get_signing_key_from_jwt(
                token
            )

            claims = jwt.decode(
                token,
                signing_key.key,
                algorithms=["RS256"],
                audience=AUTH0_AUDIENCE,
                issuer=ISSUER,
                options={
                    "require": [
                        "exp",
                        "iss",
                        "aud",
                        "sub"
                    ]
                }
            )

            print(
                "AUTH: JWT validation successful",
                flush=True
            )

        except jwt.InvalidAudienceError:

            print(
                "AUTH ERROR: InvalidAudienceError",
                flush=True
            )

            print(
                f"AUTH: Expected audience = {AUTH0_AUDIENCE}",
                flush=True
            )

            await self.reject(scope, receive, send)
            return

        except jwt.InvalidIssuerError:

            print(
                "AUTH ERROR: InvalidIssuerError",
                flush=True
            )

            print(
                f"AUTH: Expected issuer = {ISSUER}",
                flush=True
            )

            await self.reject(scope, receive, send)
            return

        except jwt.ExpiredSignatureError:

            print(
                "AUTH ERROR: ExpiredSignatureError",
                flush=True
            )

            await self.reject(scope, receive, send)
            return

        except jwt.InvalidSignatureError:

            print(
                "AUTH ERROR: InvalidSignatureError",
                flush=True
            )

            await self.reject(scope, receive, send)
            return

        except Exception as e:

            print(
                f"AUTH ERROR: {type(e).__name__}",
                flush=True
            )

            await self.reject(scope, receive, send)
            return

        # Restrict access to authorized user
        if (
            not AUTH0_ALLOWED_SUB
            or claims.get("sub") != AUTH0_ALLOWED_SUB
        ):

            print(
                "AUTH ERROR: User not authorized",
                flush=True
            )

            await JSONResponse(
                {"error": "access_denied"},
                status_code=403
            )(scope, receive, send)

            return

        print("AUTH: User authorized", flush=True)

        # Validate permission scope
        scopes = claims.get("scope", "").split()

        if AUTH0_SCOPE not in scopes:

            print(
                "AUTH ERROR: Insufficient scope",
                flush=True
            )

            print(
                f"AUTH: Required scope = {AUTH0_SCOPE}",
                flush=True
            )

            await JSONResponse(
                {"error": "insufficient_scope"},
                status_code=403,
                headers={
                    "WWW-Authenticate": (
                        'Bearer error="insufficient_scope", '
                        f'scope="{AUTH0_SCOPE}"'
                    )
                }
            )(scope, receive, send)

            return

        print(
            "AUTH SUCCESS: MCP access granted",
            flush=True
        )

        await self.app(scope, receive, send)


# ==========================================
# MCP LIFECYCLE
# ==========================================

mcp_app = mcp.streamable_http_app()


@asynccontextmanager
async def lifespan(app: FastAPI):

    print("SERVER: Starting Gemini Voice MCP", flush=True)

    async with mcp.session_manager.run():
        yield


# ==========================================
# FASTAPI APPLICATION
# ==========================================

app = FastAPI(
    title="Gemini Voice MCP",
    version="2.1.0",
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
    openapi_url=None
)


# ==========================================
# HEALTH CHECK
# ==========================================

@app.get("/")
async def health():

    return {
        "status": "online",
        "service": "Gemini Voice MCP",
        "version": "2.1.0",
        "endpoint": "/mcp",
        "authentication": "OAuth 2.1"
    }


# ==========================================
# OAUTH RESOURCE DISCOVERY
# ==========================================

@app.get("/.well-known/oauth-protected-resource")
@app.get("/.well-known/oauth-protected-resource/mcp")
async def protected_resource():

    print(
        "OAUTH: Protected resource metadata requested",
        flush=True
    )

    return {
        "resource": f"{BASE_URL}/mcp",
        "authorization_servers": [ISSUER],
        "scopes_supported": [AUTH0_SCOPE],
        "bearer_methods_supported": ["header"],
        "resource_name": "Gemini Voice MCP"
    }


# ==========================================
# MOUNT PROTECTED MCP SERVER
# ==========================================

app.mount("/", OAuthGuard(mcp_app))
