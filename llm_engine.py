import google.generativeai as genai
import json
import os
import re
from dotenv import load_dotenv

load_dotenv()

API_KEY = os.getenv("GEMINI_API_KEY")
if not API_KEY:
    raise ValueError("Missing GEMINI_API_KEY. Add it to your .env file.")

genai.configure(api_key=API_KEY)

model = genai.GenerativeModel("models/gemini-flash-lite-latest")


def _extract_json_block(text):
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        return None

    try:
        return json.loads(match.group())
    except json.JSONDecodeError:
        return None


def _normalize_chart(value):
    allowed = {"bar", "line", "pie", "scatter", "histogram", "box"}
    if isinstance(value, str) and value.lower() in allowed:
        return value.lower()
    return None


def _decide_chart_with_llm(question, schema, sql_query):
    prompt = f"""
You are a visualization assistant.

Given the user question, schema, and SQL output intent, choose exactly one chart type.

Rules:
- line: trends over time/date/month/year
- pie: part-to-whole share with limited categories
- scatter: relationship/correlation between two numeric variables
- histogram: distribution/frequency of a single numeric variable
- box: spread/outliers comparison of numeric values across categories
- bar: category comparison/ranking/default

Schema:
{schema}

Question:
{question}

SQL:
{sql_query}

Return JSON only:
{{
    "chart": "bar | line | pie | scatter | histogram | box",
  "chart_reason": "short reason"
}}
"""

    try:
        response = model.generate_content(prompt)
        data = _extract_json_block(response.text)
        if not data:
            return "bar", "Fallback to bar chart because chart classifier output was invalid."

        chart = _normalize_chart(data.get("chart"))
        reason = data.get("chart_reason")
        if chart:
            return chart, (reason or "Chart selected by LLM classifier.")
    except Exception:
        pass

    return "bar", "Fallback to bar chart because chart classifier failed."


def _looks_like_sql(sql_text):
    if not isinstance(sql_text, str):
        return False
    normalized = sql_text.strip().strip("`").lower()
    return normalized.startswith("select") or normalized.startswith("with")


def generate_query(question, schema, context=None):
    context = context or {}
    previous_question = context.get("previous_question")
    previous_sql = context.get("previous_sql")
    data_context = context.get("data_context")
    history_context = context.get("history", [])

    history_text = "\n".join(
        [f"- Q: {item.get('question', '')} | SQL: {item.get('sql', '')}" for item in history_context[:3]]
    )
    if not history_text:
        history_text = "None"

    previous_block = f"""
Previous question:
{previous_question or 'None'}

Previous SQL:
{previous_sql or 'None'}

Recent query history:
{history_text}

Optional data context (sample values and hints):
{data_context or 'None'}
"""

    prompt = f"""
You are a data analyst.

Database table name: dataset

Dataset schema:
{schema}

User question:
{question}

Conversation and retrieval context:
{previous_block}

Generate a SQLite SQL query using table name 'dataset'.
If the question cannot be answered from schema, return sql as null and include reason.
If question is a follow-up (e.g. "now filter..."), incorporate previous SQL intent when valid.
Choose chart type contextually:
- line for time trends
- pie for part-to-whole/category share
- scatter for relationship between two numeric variables
- histogram for numeric distribution
- box for outlier/spread analysis
- bar for category comparisons

Return JSON:

{{
 "sql": "SQL query OR null",
 "chart": "bar | line | pie | scatter | histogram | box",
 "reason": "short reason when sql is null",
 "chart_reason": "why this chart was selected"
}}
"""

    response = model.generate_content(prompt)

    text = response.text

    print("MODEL RESPONSE:", text)

    data = _extract_json_block(text)
    if not data:
        return {"sql": None, "chart": "bar", "reason": "Model did not return valid JSON output."}

    sql = data.get("sql") or data.get("sql_query")
    chart = _normalize_chart(data.get("chart"))
    reason = data.get("reason")
    chart_reason = data.get("chart_reason")

    if not _looks_like_sql(sql):
        fallback_reason = "Question could not be mapped to a valid SQL query for this dataset."
        if isinstance(sql, str) and not reason:
            reason = sql
        chart, chart_reason = _decide_chart_with_llm(question, schema, sql)

        return {
            "sql": None,
            "chart": chart,
            "reason": reason or fallback_reason,
            "chart_reason": chart_reason,
        }

    # Always run chart classifier so chart choice is genuinely LLM-driven, not a bar fallback.
    classified_chart, classified_reason = _decide_chart_with_llm(question, schema, sql)
    if chart is None:
        chart = classified_chart
    chart_reason = chart_reason or classified_reason

    return {"sql": sql, "chart": chart, "reason": reason, "chart_reason": chart_reason}