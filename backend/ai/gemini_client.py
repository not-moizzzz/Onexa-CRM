from google import genai
from config.settings import settings
class GeminiClient:
 def __init__(self):
  if not settings.gemini_api_key: raise RuntimeError('GEMINI_API_KEY is not configured')
  self.client=genai.Client(api_key=settings.gemini_api_key); self.model=settings.gemini_model
 def generate(self,prompt): return (self.client.models.generate_content(model=self.model,contents=prompt).text or '').strip()
