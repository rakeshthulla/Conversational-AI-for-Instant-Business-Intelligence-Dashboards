import plotly.express as px


def _numeric_columns(df):
    return df.select_dtypes(include=["number"]).columns.tolist()


def generate_chart(df, chart_type):
    cols = df.columns.tolist()
    numeric_cols = _numeric_columns(df)

    if not cols:
        return px.scatter(title="No data to visualize")

    x = cols[0]
    y = cols[1] if len(cols) > 1 else (numeric_cols[0] if numeric_cols else cols[0])

    if chart_type == "bar":
        fig = px.bar(df, x=x, y=y)

    elif chart_type == "line":
        fig = px.line(df, x=x, y=y)

    elif chart_type == "pie":
        if len(cols) < 2:
            return px.bar(df, x=x, y=y)
        fig = px.pie(df, names=x, values=y)

    elif chart_type == "scatter":
        if len(numeric_cols) >= 2:
            fig = px.scatter(df, x=numeric_cols[0], y=numeric_cols[1])
        elif len(cols) >= 2:
            fig = px.scatter(df, x=x, y=y)
        else:
            fig = px.bar(df, x=x, y=y)

    elif chart_type == "histogram":
        hist_col = numeric_cols[0] if numeric_cols else x
        fig = px.histogram(df, x=hist_col)

    elif chart_type == "box":
        if len(numeric_cols) >= 1 and len(cols) >= 2:
            target_num = numeric_cols[0]
            fig = px.box(df, x=x, y=target_num)
        elif len(numeric_cols) >= 1:
            fig = px.box(df, y=numeric_cols[0])
        else:
            fig = px.bar(df, x=x, y=y)

    else:
        fig = px.bar(df, x=x, y=y)

    return fig