import sqlite3
import pandas as pd
import re


def _compute_corr_fallback(query, conn):
    """Handle SELECT CORR(col1, col2) FROM dataset style queries for SQLite."""
    pattern = re.compile(
        r"^\s*select\s+corr\s*\(\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*,\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\)"
        r"(?:\s+as\s+([a-zA-Z_][a-zA-Z0-9_]*))?\s+from\s+dataset\s*;?\s*$",
        re.IGNORECASE,
    )
    match = pattern.match(query)
    if not match:
        return None

    col1, col2, alias = match.groups()
    alias = alias or f"corr_{col1}_{col2}"

    base_df = pd.read_sql_query(f"SELECT {col1}, {col2} FROM dataset", conn)
    if base_df.empty:
        return pd.DataFrame({alias: [None]})

    corr_value = base_df[col1].corr(base_df[col2])
    return pd.DataFrame({alias: [corr_value]})

def run_query(query):

    conn = sqlite3.connect("database/data.db")
    try:
        df = pd.read_sql_query(query, conn)
        return df
    except Exception as e:
        error_text = str(e).lower()
        if "no such function: corr" in error_text:
            fallback_df = _compute_corr_fallback(query, conn)
            if fallback_df is not None:
                return fallback_df
        raise
    finally:
        conn.close()