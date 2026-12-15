"""Anahtarınla kullanabileceğin Gemini Flash modellerini listeler."""
from google import genai
from jarvis import config

istemci = genai.Client(api_key=config.GEMINI_API_KEY)
for m in istemci.models.list():
    if "flash" in m.name and "generateContent" in (m.supported_actions or []):
        print(m.name.removeprefix("models/"))
