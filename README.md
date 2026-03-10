# Conversational BI Dashboard

## Secure Setup

1. Install dependencies:

```bash
pip install -r requirements.txt
```

2. Create your local secrets file:

```bash
cp .env.example .env
```

3. Open `.env` and set your Gemini key:

```env
GEMINI_API_KEY=your_real_key_here
```

## Run

```bash
streamlit run app.py
```

## Git Safety

- `.env` is excluded via `.gitignore`.
- Only commit `.env.example`.
- If any API key was previously hardcoded, rotate it in Google AI Studio before pushing.
