def detect_schema(df):

    schema = []

    for col in df.columns:
        dtype = str(df[col].dtype)

        if "int" in dtype or "float" in dtype:
            col_type = "numeric"
        elif "date" in dtype:
            col_type = "datetime"
        else:
            col_type = "categorical"

        schema.append({"column": col, "type": col_type})

    return schema