import os
import base64
import io
import wave
import hmac
from dotenv import load_dotenv
from google import genai
from google.genai import types
from mcp.server.fastmcp import FastMCP
from starlette.responses import Response

load_dotenv()
mcp = FastMCP(
    "Gemini Voiceover",
    host="0.0.0.0",
    port=int(os.getenv("PORT", "8000")),
    stateless_http=True,
    json_response=True,
    streamable_http_path="/mcp"
)
@mcp.tool()
def generate_voiceover(text: str, voice: str = 'Kore', style: str = 'Warm, natural narration') -> dict:
    """Generate a WAV voiceover. Returns base64 WAV audio for short scripts."""
    if not text.strip() or len(text) > 1500:
        raise ValueError('Provide 1–1500 characters of narration.')
    client = genai.Client(api_key=os.environ['GEMINI_API_KEY'])
    response = client.models.generate_content(
        model=os.getenv('GEMINI_TTS_MODEL', 'gemini-2.5-flash-preview-tts'),
        contents=f'Speak in this style: {style}\nRead the following narration verbatim:\n{text}',
        config=types.GenerateContentConfig(response_modalities=['AUDIO'], speech_config=types.SpeechConfig(voice_config=types.VoiceConfig(prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice))))
    )
    pcm = next((p.inline_data.data for c in response.candidates or [] for p in c.content.parts or [] if p.inline_data and p.inline_data.data), None)
    if not pcm:
        raise RuntimeError('Gemini returned no audio.')
    buf = io.BytesIO()
    with wave.open(buf, 'wb') as wav:
        wav.setnchannels(1); wav.setsampwidth(2); wav.setframerate(24000); wav.writeframes(pcm)
    return {'mime_type': 'audio/wav', 'audio_base64': base64.b64encode(buf.getvalue()).decode('ascii')}

class BearerGuard:
    def __init__(self, app): self.app = app
    async def __call__(self, scope, receive, send):
        if scope['type'] == 'http':
            token = os.getenv('MCP_TOKEN', '')
            supplied = dict(scope.get('headers', [])).get(b'authorization', b'')
            if not token or not hmac.compare_digest(supplied, ('Bearer ' + token).encode()):
                await Response('Unauthorized', status_code=401)(scope, receive, send)
                return
        await self.app(scope, receive, send)

app = BearerGuard(mcp.streamable_http_app())
