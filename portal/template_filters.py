from datetime import date

from portal.settings import app


_MONTH_NAMES = (
    "", "ene.", "feb.", "mar.", "abr.", "may.", "jun.",
    "jul.", "ago.", "sep.", "oct.", "nov.", "dic.",
)


@app.template_filter("fecha")
def format_fecha(value: str | None) -> str:
    if not value:
        return "—"
    try:
        raw = str(value)
        date_part = raw[:10]
        time_part = raw[11:16] if len(raw) > 10 else ""
        formatted_date = date.fromisoformat(date_part)
        formatted = (
            f"{formatted_date.day} {_MONTH_NAMES[formatted_date.month]} "
            f"{formatted_date.year}"
        )
        if time_part:
            formatted += f", {time_part}"
        return formatted
    except (ValueError, IndexError):
        return str(value)


@app.template_filter("moneda_cop")
def format_moneda_cop(value: int | str | None) -> str:
    if value is None or value == "":
        return "—"
    return f"$ {int(value):,}".replace(",", ".")


@app.template_filter("nombre_saludo")
def format_nombre_saludo(value: str | None) -> str:
    parts = value.split() if value else []
    if not parts:
        return ""

    if len(parts) == 1:
        return parts[0].title()
    if len(parts) >= 3:
        first_name = parts[2]
        surname = parts[0]
    else:
        first_name = parts[1]
        surname = parts[0]

    return f"{first_name.title()} {surname.title()}"


@app.template_filter("nombre_firma")
def format_nombre_firma(value: str | None) -> str:
    parts = value.split() if value else []
    if not parts:
        return ""
    if len(parts) == 1:
        return parts[0].title()
    if len(parts) >= 3:
        first_name = parts[2]
        surname = parts[0]
    else:
        first_name = parts[1]
        surname = parts[0]
    return f"{surname.title()} {first_name[0].upper()}."
