# Gemini voice-over MCP

1. Install Python 3.11+ and run `python -m pip install -r requirements.txt`.
2. Edit `.env` locally. Obtain a Gemini API key from Google AI Studio. Generate a random MCP token with `python -c "import secrets; print(secrets.token_urlsafe(32))"`.
3. Run `python -m uvicorn server:app --host 127.0.0.1 --port 8000`.
4. The Streamable HTTP MCP endpoint is `http://127.0.0.1:8000/mcp`. Use an MCP client that supports custom Authorization headers: `Authorization: Bearer YOUR_MCP_TOKEN`.
5. For remote access deploy with HTTPS, set secrets through your host's environment settings, and run `python -m uvicorn server:app --host 0.0.0.0 --port $PORT` (Linux shell). Never publish your .env. Add rate limits before exposing a paid API publicly.

The tool returns base64 WAV data, not a hosted download URL. Decode it with `base64.b64decode(result['audio_base64'])` and write the bytes to a .wav file. Long audio can exceed client response limits. The model ID is configurable if Google changes availability. The implementation assumes Gemini's standard 24 kHz mono 16-bit PCM output.

ChatGPT compatibility is not guaranteed: this sample uses static bearer authentication, not OAuth discovery. A ChatGPT custom MCP integration may require OAuth and a hosted audio delivery mechanism. Do not disable authentication to work around this. This starter is intended for testing with a compatible MCP client first. No live Gemini call or ChatGPT connection has been tested.
