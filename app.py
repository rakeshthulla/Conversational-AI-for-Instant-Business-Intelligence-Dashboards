import streamlit as st
import pandas as pd
import sqlite3
import re
import html
from io import StringIO, BytesIO
from itertools import product
from datetime import datetime

from schema_detector import detect_schema
from llm_engine import generate_query
from sql_engine import run_query
from chart_engine import generate_chart

st.set_page_config(page_title="Conversational BI Dashboard", layout="wide")


def render_page_style():
    st.markdown(
        """
        <style>
        @import url('https://fonts.googleapis.com/css2?family=Manrope:wght@400;600;700;800&display=swap');

        :root {
            --bg-grad-a: #08142a;
            --bg-grad-b: #153a52;
            --accent: #25c2a0;
            --accent-soft: #9de8d8;
            --text-main: #f4f7fb;
            --text-muted: #c0c8d4;
            --card-bg: rgba(11, 22, 38, 0.78);
            --card-border: rgba(157, 232, 216, 0.22);
        }

        .stApp {
            font-family: 'Manrope', 'Segoe UI', sans-serif;
            background: radial-gradient(1200px 520px at 5% -10%, #204f66 0%, rgba(32,79,102,0) 70%),
                        linear-gradient(125deg, var(--bg-grad-a) 0%, var(--bg-grad-b) 100%);
        }

        .hero {
            padding: 1.1rem 1.2rem;
            border: 1px solid var(--card-border);
            background: var(--card-bg);
            border-radius: 16px;
            margin-bottom: 1rem;
            animation: fadeIn 0.45s ease-out;
        }

        .hero h1 {
            margin: 0;
            color: var(--text-main);
            font-weight: 800;
            letter-spacing: 0.3px;
            font-size: 2rem;
        }

        .hero p {
            margin: 0.5rem 0 0 0;
            color: var(--text-muted);
            font-size: 1rem;
        }

        .stat-card {
            border: 1px solid var(--card-border);
            border-radius: 14px;
            padding: 0.8rem 1rem;
            background: var(--card-bg);
            margin-bottom: 0.7rem;
        }

        .stat-title {
            color: var(--text-muted);
            font-size: 0.78rem;
            text-transform: uppercase;
            letter-spacing: 0.9px;
        }

        .stat-value {
            color: var(--accent-soft);
            font-size: 1.35rem;
            font-weight: 700;
            margin-top: 0.2rem;
        }

        .stTabs [data-baseweb="tab-list"] {
            gap: 0.4rem;
        }

        .stTabs [data-baseweb="tab"] {
            border-radius: 999px;
            background: rgba(6, 15, 28, 0.65);
            border: 1px solid rgba(157, 232, 216, 0.18);
            color: var(--text-muted);
            padding: 0.45rem 0.95rem;
            font-weight: 600;
        }

        .stTabs [aria-selected="true"] {
            color: #04201a;
            background: linear-gradient(90deg, #5ce7ca, var(--accent));
            border-color: transparent;
        }

        @keyframes fadeIn {
            from { opacity: 0; transform: translateY(4px); }
            to { opacity: 1; transform: translateY(0); }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def init_session_state():
    if "sql_query" not in st.session_state:
        st.session_state.sql_query = None
    if "chart_type" not in st.session_state:
        st.session_state.chart_type = "bar"
    if "query_result" not in st.session_state:
        st.session_state.query_result = None
    if "query_reason" not in st.session_state:
        st.session_state.query_reason = None
    if "query_history" not in st.session_state:
        st.session_state.query_history = []
    if "last_question" not in st.session_state:
        st.session_state.last_question = None
    if "chart_reason" not in st.session_state:
        st.session_state.chart_reason = None
    if "chart_override" not in st.session_state:
        st.session_state.chart_override = "bar"


render_page_style()
init_session_state()

st.markdown(
    """
    <div class="hero">
        <h1>Conversational BI Studio</h1>
        <p>Upload a dataset, explore it in tabs, then ask questions in natural language to generate SQL and charts.</p>
    </div>
    """,
    unsafe_allow_html=True,
)


def load_csv_with_fallbacks(uploaded_file):
    """Try common encoding/separator combinations for messy CSV files."""
    attempts = []
    encodings = ["utf-8", "utf-8-sig", "latin-1", "cp1252"]
    separators = [None, ",", ";", "\t", "|"]
    best_df = None
    best_score = -1

    for encoding, sep in product(encodings, separators):
        uploaded_file.seek(0)
        kwargs = {
            "encoding": encoding,
            "low_memory": False,
            "engine": "python" if sep is None else "c",
        }

        if sep is None:
            kwargs["sep"] = None
            kwargs["engine"] = "python"
        else:
            kwargs["sep"] = sep

        try:
            df = pd.read_csv(uploaded_file, **kwargs)
            col_count = len(df.columns)
            non_empty_rows = int(df.dropna(how="all").shape[0]) if col_count > 0 else 0
            unnamed_cols = int(df.columns.astype(str).str.match(r"^Unnamed", case=False).sum()) if col_count > 0 else 0
            named_cols = col_count - unnamed_cols
            # Prefer parses with meaningful headers over generic unnamed columns.
            score = (named_cols * 1000000) + (col_count * 1000) + non_empty_rows

            if col_count > 0 and score > best_score:
                best_df = df
                best_score = score
        except Exception as e:
            attempts.append(f"encoding={encoding}, sep={repr(sep)} -> {e}")

    if best_df is not None:
        return best_df, None

    return None, attempts


def load_embedded_campaign_table(uploaded_file):
    """Extract real CSV rows from web-archive style payloads."""
    uploaded_file.seek(0)
    raw_bytes = uploaded_file.read()
    if not raw_bytes:
        return None

    text = raw_bytes.decode("latin-1", errors="ignore")
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)

    lowered = text.lower()
    # Skip expensive recovery unless file looks like wrapped web resource content.
    if "bplist" not in lowered and "webresource" not in lowered and "campaign_id" not in lowered:
        return None

    text = html.unescape(text)
    text = text.replace("\\t", "\t").replace("\\n", "\n")
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"</(p|div|tr|pre)>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", "", text)

    header_match = re.search(r"Campaign_ID[\t,][\s\S]*?\bDate\b", text, flags=re.IGNORECASE)
    if not header_match:
        return None

    header_text = re.sub(r"\s+", " ", header_match.group(0)).strip()
    delimiter = "\t" if "\t" in header_text else ","
    if delimiter == "\t":
        header_parts = [part.strip() for part in header_text.split("\t") if part.strip()]
        header_line = "\t".join(header_parts)
    else:
        header_parts = [part.strip() for part in header_text.split(",") if part.strip()]
        header_line = ",".join(header_parts)

    payload = text[header_match.end():]
    row_prefix = r"[A-Z]{2,4}-CMP-\d{3,6}"
    boundary = rf"\s+({row_prefix}[\t,])"
    payload = re.sub(boundary, r"\n\1", payload)

    row_lines = []
    for line in payload.splitlines():
        compact = re.sub(r"\s+", " ", line).strip()
        if re.match(rf"^{row_prefix}[\t,]", compact):
            row_lines.append(compact)

    if not row_lines:
        return None

    candidate_csv = header_line + "\n" + "\n".join(row_lines)

    try:
        recovered = pd.read_csv(StringIO(candidate_csv), sep=delimiter, engine="python", on_bad_lines="skip")
    except Exception:
        return None

    if len(recovered.columns) <= 1:
        alt_delim = "," if delimiter == "\t" else "\t"
        try:
            recovered = pd.read_csv(StringIO(candidate_csv), sep=alt_delim, engine="python", on_bad_lines="skip")
        except Exception:
            return None

    recovered = recovered.dropna(axis=0, how="all")
    recovered.columns = [str(c).strip() for c in recovered.columns]
    if len(recovered.columns) >= 5 and recovered.shape[0] > 0:
        return recovered

    return None


def sanitize_columns(columns):
    """Return SQLite-safe, non-empty, unique column names."""
    cleaned = []
    seen = {}

    for idx, col in enumerate(columns, start=1):
        name = "" if col is None else str(col).strip()
        name = re.sub(r"\s+", "_", name)
        name = re.sub(r"[^0-9a-zA-Z_]", "", name)

        if not name:
            name = f"column_{idx}"

        if name[0].isdigit():
            name = f"col_{name}"

        count = seen.get(name, 0)
        seen[name] = count + 1
        unique_name = name if count == 0 else f"{name}_{count + 1}"
        cleaned.append(unique_name)

    return cleaned


def normalize_date_columns(df):
    """Convert date-like text columns to SQLite-friendly ISO date strings."""
    normalized = df.copy()

    for col in normalized.columns:
        col_name = str(col).lower()
        if "date" not in col_name and "time" not in col_name:
            continue

        series = normalized[col]
        if pd.api.types.is_datetime64_any_dtype(series):
            normalized[col] = series.dt.strftime("%Y-%m-%d")
            continue

        if series.dtype == object:
            parsed = pd.to_datetime(series, errors="coerce", dayfirst=True)
            parse_ratio = float(parsed.notna().mean())
            if parse_ratio >= 0.6:
                normalized[col] = parsed.dt.strftime("%Y-%m-%d")

    return normalized


def is_sql_select_query(query):
    """Allow only read-only SELECT/CTE queries."""
    if not query:
        return False

    normalized = query.strip().strip("`").lower()
    return normalized.startswith("select") or normalized.startswith("with")


def add_history(question, sql_query, status, message, rows=0):
    entry = {
        "time": datetime.now().strftime("%H:%M:%S"),
        "question": question,
        "status": status,
        "rows": rows,
        "sql": sql_query or "",
        "message": message or "",
    }
    st.session_state.query_history.insert(0, entry)
    st.session_state.query_history = st.session_state.query_history[:5]


def looks_datetime_series(series):
    if pd.api.types.is_datetime64_any_dtype(series):
        return True
    sample = series.dropna().astype(str).head(40)
    if sample.empty:
        return False
    parsed = pd.to_datetime(sample, errors="coerce", dayfirst=True)
    return parsed.notna().mean() >= 0.6


def choose_chart_type(question, result_df, llm_chart):
    allowed = {"bar", "line", "pie"}
    llm_chart = llm_chart if llm_chart in allowed else "bar"
    if result_df.shape[1] < 2:
        return llm_chart, "Only one result column available; chart choice kept as default."

    x_col = result_df.columns[0]
    y_col = result_df.columns[1]
    question_l = (question or "").lower()

    y_is_numeric = pd.api.types.is_numeric_dtype(result_df[y_col])
    x_is_datetime = looks_datetime_series(result_df[x_col]) or any(
        token in str(x_col).lower() for token in ["date", "time", "month", "year", "day"]
    )
    x_unique = int(result_df[x_col].nunique(dropna=True))

    pie_keywords = ["share", "split", "distribution", "proportion", "percentage", "contribution", "breakdown"]
    asks_composition = any(k in question_l for k in pie_keywords)

    if x_is_datetime and y_is_numeric:
        return "line", "Time-like x-axis detected; line chart is best for trend analysis."

    if y_is_numeric and asks_composition and 2 <= x_unique <= 10:
        return "pie", "Part-to-whole intent detected with limited categories."

    if y_is_numeric:
        return "bar", "Category comparison detected; bar chart is most readable."

    return llm_chart, "Fallback to model-selected chart."


def build_data_context(df):
    context_rows = []
    for col in df.columns[:12]:
        sample_values = df[col].dropna().astype(str).head(3).tolist()
        context_rows.append({
            "column": col,
            "dtype": str(df[col].dtype),
            "sample_values": sample_values,
            "null_ratio": round(float(df[col].isna().mean()), 3),
        })
    return context_rows


def load_uploaded_dataset(uploaded_file):
    file_name = (uploaded_file.name or "").lower()
    if file_name.endswith((".xlsx", ".xls")):
        uploaded_file.seek(0)
        return pd.read_excel(uploaded_file), None, "excel"
    if file_name.endswith(".json"):
        uploaded_file.seek(0)
        return pd.read_json(uploaded_file), None, "json"

    recovered_df = load_embedded_campaign_table(uploaded_file)
    if recovered_df is not None:
        return recovered_df, None, "embedded"

    df, read_errors = load_csv_with_fallbacks(uploaded_file)
    return df, read_errors, "csv"


def recover_embedded_table(df):
    """Recover table content from one-column web archive exports (bplist/WebResource)."""
    if len(df.columns) != 1:
        return df, False

    only_col = str(df.columns[0])
    series = df.iloc[:, 0].astype(str).fillna("")
    probe_blob = (only_col + "\n" + "\n".join(series.head(50).tolist())).lower()

    hints = ["bplist", "webresource", "<pre", "campaign_id", "\\t", "\t"]
    if not any(h in probe_blob for h in hints):
        return df, False

    raw_text = "\n".join(series.tolist())
    raw_text = html.unescape(raw_text)
    raw_text = raw_text.replace("\\t", "\t").replace("\\n", "\n")
    raw_text = re.sub(r"<br\s*/?>", "\n", raw_text, flags=re.IGNORECASE)
    raw_text = re.sub(r"</(p|div|tr|pre)>", "\n", raw_text, flags=re.IGNORECASE)
    raw_text = re.sub(r"<[^>]+>", "", raw_text)

    lines = [line.strip("\ufeff ") for line in raw_text.splitlines()]

    # Attempt 1: Parse embedded TSV payload.
    tabular_lines = [line for line in lines if line.count("\t") >= 2]

    def header_like(line):
        parts = [p.strip() for p in line.split("\t") if p.strip()]
        if len(parts) < 3:
            return False
        alpha_parts = sum(bool(re.search(r"[A-Za-z]", p)) for p in parts)
        short_parts = sum(len(p) <= 60 for p in parts)
        return alpha_parts >= max(3, int(0.7 * len(parts))) and short_parts == len(parts)

    if tabular_lines:
        start_idx = 0
        for i, line in enumerate(tabular_lines):
            if header_like(line):
                start_idx = i
                break

        candidate_text = "\n".join(tabular_lines[start_idx:])

        try:
            recovered = pd.read_csv(StringIO(candidate_text), sep="\t", engine="python")
            recovered = recovered.dropna(axis=0, how="all")
            if len(recovered.columns) >= 2:
                return recovered, True
        except Exception:
            pass

    # Attempt 2: Parse embedded CSV payload wrapped inside HTML/pre text.
    header_match = re.search(r"Campaign_ID\s*,\s*Campaign_Type[\s\S]*?\bDate\b", raw_text, flags=re.IGNORECASE)
    if not header_match:
        return df, False

    header_text = header_match.group(0)
    header_line = ",".join([h.strip() for h in header_text.split(",")])
    remaining = raw_text[header_match.end():]

    # Rows in this export are often glued together with large whitespace blocks.
    remaining = re.sub(r"\s+(NY-CMP-\d+)", r"\n\1", remaining)
    row_lines = [line.strip() for line in remaining.splitlines() if line.strip().startswith("NY-CMP-")]

    if not row_lines:
        return df, False

    candidate_csv = header_line + "\n" + "\n".join(row_lines)

    try:
        recovered = pd.read_csv(StringIO(candidate_csv), sep=",", engine="python")
    except Exception:
        return df, False

    recovered = recovered.dropna(axis=0, how="all")
    if len(recovered.columns) >= 2:
        return recovered, True

    return df, False

uploaded_file = st.file_uploader("Upload Dataset", type=["csv", "xlsx", "xls", "json"])

if uploaded_file:
    df, read_errors, parse_mode = load_uploaded_dataset(uploaded_file)
    if parse_mode == "embedded" and df is not None:
        st.info(f"Recovered dataset from embedded web-archive payload ({df.shape[0]} rows, {df.shape[1]} columns).")
    elif parse_mode == "csv":
        st.caption("Using standard CSV parser fallback path.")
    elif parse_mode == "excel":
        st.caption("Excel file loaded successfully.")
    elif parse_mode == "json":
        st.caption("JSON file loaded successfully.")

    if df is None:
        st.error("Failed to read CSV file.")
        with st.expander("Show parser details"):
            st.code("\n".join(read_errors[-5:]))
        st.info("Tip: open the file once in Excel/Sheets and export it again as a standard CSV (UTF-8, comma-separated).")
        st.stop()

    # Stop if dataset invalid
    if df.empty or len(df.columns) == 0:
        st.error("Dataset could not be parsed correctly.")
        st.stop()

    # Recover tabular data from web archive style exports when possible
    df, recovered_from_blob = recover_embedded_table(df)
    if recovered_from_blob:
        st.info("Recovered tabular data from embedded web archive content.")

    # Remove known corrupted metadata columns only if this does not erase all columns
    metadata_mask = df.columns.astype(str).str.contains("WebResource|bplist", na=False, case=False)
    if metadata_mask.any() and (~metadata_mask).any():
        df = df.loc[:, ~metadata_mask]

    # Remove empty columns only if at least one non-empty column remains
    non_empty_mask = ~df.isna().all(axis=0)
    if non_empty_mask.any():
        df = df.loc[:, non_empty_mask]

    # Normalize and sanitize column names for SQLite compatibility
    df.columns = sanitize_columns(df.columns)
    df = normalize_date_columns(df)

    # Dataset can become invalid after cleanup
    if df.empty or len(df.columns) == 0:
        st.error("Dataset has no usable rows/columns after cleanup.")
        st.stop()

    # Save dataset to SQLite
    try:
        with sqlite3.connect("database/data.db") as conn:
            df.to_sql(
                "dataset",
                conn,
                if_exists="replace",
                index=False
            )
    except Exception as e:
        st.error("Failed to write dataset to SQLite.")
        st.write(e)
        with st.expander("Detected column names"):
            st.write(df.columns.tolist())
        st.stop()

    # Detect schema
    schema = detect_schema(df)
    data_context = build_data_context(df)

    tab_upload, tab_explore, tab_query, tab_results = st.tabs(
        ["Upload Summary", "Data Explorer", "Ask AI", "Results"]
    )

    with tab_upload:
        c1, c2, c3 = st.columns(3)
        c1.markdown(
            f"""
            <div class="stat-card">
                <div class="stat-title">Rows</div>
                <div class="stat-value">{df.shape[0]:,}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        c2.markdown(
            f"""
            <div class="stat-card">
                <div class="stat-title">Columns</div>
                <div class="stat-value">{df.shape[1]}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        c3.markdown(
            f"""
            <div class="stat-card">
                <div class="stat-title">Numeric Fields</div>
                <div class="stat-value">{int(df.select_dtypes(include=['number']).shape[1])}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        st.subheader("Preview")
        st.dataframe(df.head(12), use_container_width=True)

    with tab_explore:
        st.subheader("Detected Columns")
        st.write(df.columns.tolist())
        st.subheader("Detected Schema")
        st.dataframe(pd.DataFrame(schema), use_container_width=True)

        pick_col = st.selectbox("Inspect a column", options=df.columns.tolist())
        col_left, col_right = st.columns([2, 1])
        with col_left:
            st.write(f"Sample values from `{pick_col}`")
            st.dataframe(df[[pick_col]].head(10), use_container_width=True)
        with col_right:
            st.write("Stats")
            st.write({
                "dtype": str(df[pick_col].dtype),
                "null_count": int(df[pick_col].isna().sum()),
                "unique_values": int(df[pick_col].nunique(dropna=True)),
            })

    with tab_query:
        st.subheader("Ask a question")
        query = st.text_input(
            "Example: Show total revenue by campaign type",
            key="nl_question",
        )
        follow_up_mode = st.checkbox(
            "Use previous query as context (follow-up mode)",
            value=True,
            help="Enable this for prompts like 'now filter this to ...'",
        )

        if st.button("Generate Insights", use_container_width=True):
            if not query.strip():
                st.warning("Please enter a question first.")
            else:
                with st.spinner("Generating insights..."):
                    context_payload = {
                        "previous_question": st.session_state.last_question if follow_up_mode else None,
                        "previous_sql": st.session_state.sql_query if follow_up_mode else None,
                        "history": st.session_state.query_history,
                        "data_context": data_context,
                    }
                    result = generate_query(query, schema, context=context_payload)

                    sql_query = result.get("sql")
                    chart_type = result.get("chart", "bar")
                    reason = result.get("reason")
                    llm_chart_reason = result.get("chart_reason")

                    if not sql_query:
                        st.session_state.sql_query = None
                        st.session_state.query_result = None
                        st.session_state.query_reason = reason or "AI could not generate SQL query."
                        add_history(query, None, "failed", st.session_state.query_reason)
                    elif not is_sql_select_query(sql_query):
                        st.session_state.sql_query = None
                        st.session_state.query_result = None
                        st.session_state.query_reason = reason or "AI returned non-SQL or unsupported SQL output."
                        add_history(query, sql_query, "failed", st.session_state.query_reason)
                    elif "dataset" not in sql_query.lower():
                        st.session_state.sql_query = None
                        st.session_state.query_result = None
                        st.session_state.query_reason = "Invalid SQL generated. Must use table 'dataset'."
                        add_history(query, sql_query, "failed", st.session_state.query_reason)
                    else:
                        try:
                            data = run_query(sql_query)
                            if data.empty:
                                st.session_state.sql_query = sql_query
                                st.session_state.query_result = None
                                st.session_state.query_reason = "Query returned no results."
                                st.session_state.chart_reason = llm_chart_reason
                                add_history(query, sql_query, "no-results", st.session_state.query_reason)
                            else:
                                st.session_state.sql_query = sql_query
                                # Use LLM chart decision directly for automatic visualization.
                                st.session_state.chart_type = chart_type
                                # Keep UI selector aligned with LLM decision for each new query.
                                st.session_state.chart_override = chart_type
                                st.session_state.query_result = data
                                st.session_state.query_reason = None
                                st.session_state.chart_reason = llm_chart_reason or "Chart selected by LLM based on your query intent."
                                st.session_state.last_question = query
                                add_history(query, sql_query, "success", "Query executed successfully.", rows=int(data.shape[0]))
                        except Exception as e:
                            st.session_state.sql_query = sql_query
                            st.session_state.query_result = None
                            st.session_state.query_reason = f"SQL execution failed: {e}"
                            st.session_state.chart_reason = None
                            add_history(query, sql_query, "failed", st.session_state.query_reason)

        if st.session_state.query_reason:
            st.warning(st.session_state.query_reason)
        if st.session_state.sql_query:
            st.caption("Latest generated SQL")
            st.code(st.session_state.sql_query, language="sql")
        if st.session_state.chart_reason:
            st.caption(f"Chart selection note: {st.session_state.chart_reason}")

        st.subheader("Recent Query History")
        if not st.session_state.query_history:
            st.caption("No queries yet.")
        else:
            history_df = pd.DataFrame(st.session_state.query_history)
            st.dataframe(
                history_df[["time", "status", "rows", "question"]],
                use_container_width=True,
                hide_index=True,
            )
            with st.expander("Show full history details"):
                st.dataframe(history_df, use_container_width=True, hide_index=True)

    with tab_results:
        st.subheader("Insight Dashboard")
        if st.session_state.query_result is None:
            st.info("Run a query from the 'Ask AI' tab to view chart and result table here.")
        else:
            result_df = st.session_state.query_result

            kpi_cols = result_df.select_dtypes(include=["number"]).columns.tolist()
            if kpi_cols:
                st.write("Quick KPIs")
                kpi_cards = st.columns(min(4, len(kpi_cols)))
                for i, col in enumerate(kpi_cols[:4]):
                    total_value = result_df[col].sum()
                    kpi_cards[i].metric(label=f"Total {col}", value=f"{total_value:,.2f}")

            csv_data = result_df.to_csv(index=False).encode("utf-8")
            d1, d2 = st.columns(2)
            d1.download_button(
                "Download Result CSV",
                data=csv_data,
                file_name="query_result.csv",
                mime="text/csv",
                use_container_width=True,
            )

            st.dataframe(result_df, use_container_width=True)
            if result_df.shape[1] >= 2:
                selected_chart = st.selectbox(
                    "Chart type",
                    options=["bar", "line", "pie", "scatter", "histogram", "box"],
                    index=["bar", "line", "pie", "scatter", "histogram", "box"].index(st.session_state.chart_override)
                    if st.session_state.chart_override in ["bar", "line", "pie", "scatter", "histogram", "box"]
                    else 0,
                    key="chart_override",
                )
                st.session_state.chart_type = selected_chart

                fig = generate_chart(result_df, st.session_state.chart_type)
                st.plotly_chart(fig, use_container_width=True)

                try:
                    fig_bytes = fig.to_image(format="png")
                    d2.download_button(
                        "Download Chart PNG",
                        data=BytesIO(fig_bytes),
                        file_name="query_chart.png",
                        mime="image/png",
                        use_container_width=True,
                    )
                except Exception:
                    d2.info("Install kaleido to enable PNG chart download.")
            else:
                st.info("Need at least 2 columns in the result to generate a chart.")
else:
    st.info("Upload a CSV file to start exploring your data.")