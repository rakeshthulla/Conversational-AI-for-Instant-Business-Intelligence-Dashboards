import google.generativeai as genai
import os
from dotenv import load_dotenv

load_dotenv()

api_key = os.getenv("GEMINI_API_KEY")
if not api_key:
    raise ValueError("Missing GEMINI_API_KEY. Add it to your .env file.")

genai.configure(api_key=api_key)

for model in genai.list_models():
    print(model.name)