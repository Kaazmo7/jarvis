import asyncio
import csv
from datetime import datetime

CATEGORIES = [
    "food", "groceries", "transport", "shopping", "utilities",
    "entertainment", "health", "subscriptions", "income", "other",
]

_DATE_FORMATS = ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y")
_DESCRIPTION_HEADERS = ("description", "merchant", "payee", "memo", "name", "details")
_DEBIT_HEADERS = ("debit", "withdrawal")
_CREDIT_HEADERS = ("credit", "deposit")


def _find_column(headers: list[str], candidates: tuple[str, ...]) -> str | None:
    for candidate in candidates:
        for header in headers:
            if candidate in header.lower():
                return header
    return None


def _parse_date(raw: str) -> str:
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(raw.strip(), fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    raise ValueError(f"unrecognized date format: {raw!r}")


def _parse_amount(raw: str) -> float:
    cleaned = raw.strip().replace("$", "").replace(",", "")
    if cleaned.startswith("(") and cleaned.endswith(")"):
        cleaned = "-" + cleaned[1:-1]
    return float(cleaned)


def _parse_csv(file_path: str) -> list[dict]:
    """Parse a bank CSV export into [{date, description, amount}, ...].

    Column layout is auto-detected from common header names; amounts come from
    a single signed Amount column or a Debit/Credit pair (debit → negative).
    Rows with an unparseable date/amount (header repeats, summary footers) are
    skipped rather than failing the whole import.
    """
    with open(file_path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        headers = list(reader.fieldnames or [])
        date_col = _find_column(headers, ("date",))
        desc_col = _find_column(headers, _DESCRIPTION_HEADERS)
        amount_col = _find_column(headers, ("amount",))
        debit_col = _find_column(headers, _DEBIT_HEADERS)
        credit_col = _find_column(headers, _CREDIT_HEADERS)

        missing = []
        if date_col is None:
            missing.append("date")
        if desc_col is None:
            missing.append("description")
        if amount_col is None and debit_col is None and credit_col is None:
            missing.append("amount (or debit/credit)")
        if missing:
            raise ValueError(
                f"Could not find {', '.join(missing)} column(s) in CSV headers: {headers}"
            )

        rows = []
        for row in reader:
            try:
                date = _parse_date(row[date_col] or "")
                if amount_col is not None and (row[amount_col] or "").strip():
                    amount = _parse_amount(row[amount_col])
                elif debit_col is not None and (row.get(debit_col) or "").strip():
                    amount = -abs(_parse_amount(row[debit_col]))
                elif credit_col is not None and (row.get(credit_col) or "").strip():
                    amount = abs(_parse_amount(row[credit_col]))
                else:
                    continue
            except ValueError:
                continue
            rows.append({
                "date": date,
                "description": (row[desc_col] or "").strip(),
                "amount": amount,
            })
        return rows


async def parse_csv(file_path: str) -> list[dict]:
    return await asyncio.to_thread(_parse_csv, file_path)
