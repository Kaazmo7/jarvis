import pytest

import agent
import memory
from tests.conftest import make_text_response, make_tool_call_response
from tools.finance import _parse_csv


# --- CSV parser -------------------------------------------------------------

def _write_csv(tmp_path, content: str) -> str:
    path = tmp_path / "export.csv"
    path.write_text(content, encoding="utf-8")
    return str(path)


def test_parse_csv_standard_amount_layout(tmp_path):
    path = _write_csv(tmp_path, (
        "Date,Description,Amount\n"
        "2026-07-01,COFFEE SHOP,-4.50\n"
        "07/02/2026,PAYCHECK,\"$1,200.00\"\n"
        "07/03/2026,REFUND,(25.00)\n"
    ))
    rows = _parse_csv(path)
    assert rows == [
        {"date": "2026-07-01", "description": "COFFEE SHOP", "amount": -4.50},
        {"date": "2026-07-02", "description": "PAYCHECK", "amount": 1200.00},
        {"date": "2026-07-03", "description": "REFUND", "amount": -25.00},
    ]


def test_parse_csv_debit_credit_layout(tmp_path):
    path = _write_csv(tmp_path, (
        "Posted Date,Payee,Debit,Credit\n"
        "07/01/2026,GROCERY STORE,52.10,\n"
        "07/02/2026,DEPOSIT,,500.00\n"
    ))
    rows = _parse_csv(path)
    assert rows == [
        {"date": "2026-07-01", "description": "GROCERY STORE", "amount": -52.10},
        {"date": "2026-07-02", "description": "DEPOSIT", "amount": 500.00},
    ]


def test_parse_csv_skips_unparseable_rows(tmp_path):
    path = _write_csv(tmp_path, (
        "Date,Description,Amount\n"
        "not-a-date,JUNK HEADER REPEAT,0\n"
        "2026-07-01,REAL ROW,-1.00\n"
        "2026-07-02,NO AMOUNT,\n"
    ))
    rows = _parse_csv(path)
    assert rows == [{"date": "2026-07-01", "description": "REAL ROW", "amount": -1.00}]


def test_parse_csv_unmappable_headers_raises(tmp_path):
    path = _write_csv(tmp_path, "Foo,Bar\n1,2\n")
    with pytest.raises(ValueError) as exc:
        _parse_csv(path)
    assert "Foo" in str(exc.value)  # names the actual headers


# --- memory functions ---------------------------------------------------------

_ROWS = [
    {"date": "2026-06-15", "description": "OLD GROCERY", "amount": -30.00, "category": "groceries"},
    {"date": "2026-07-01", "description": "COFFEE SHOP", "amount": -4.50, "category": "food"},
    {"date": "2026-07-02", "description": "PAYCHECK", "amount": 1200.00, "category": "income"},
    {"date": "2026-07-03", "description": "BUS FARE", "amount": -2.75, "category": "transport"},
]


async def test_add_transactions_dedupes_on_reimport():
    assert await memory.add_transactions(_ROWS) == 4
    # Re-import of an overlapping export: only the genuinely new row lands.
    again = _ROWS[1:] + [
        {"date": "2026-07-04", "description": "NEW ROW", "amount": -1.00, "category": "other"}
    ]
    assert await memory.add_transactions(again) == 1


async def test_list_transactions_filters():
    await memory.add_transactions(_ROWS)
    july = await memory.list_transactions(period="2026-07")
    assert [t["description"] for t in july] == ["BUS FARE", "PAYCHECK", "COFFEE SHOP"]
    food = await memory.list_transactions(category="food")
    assert [t["description"] for t in food] == ["COFFEE SHOP"]
    year = await memory.list_transactions(period="2026", limit=2)
    assert len(year) == 2


async def test_get_spending_summary_aggregates():
    await memory.add_transactions(_ROWS)
    summary = await memory.get_spending_summary(period="2026-07")
    assert summary["spending"] == {"food": 4.50, "transport": 2.75}
    assert summary["income"] == 1200.00
    assert summary["net"] == pytest.approx(1192.75)
    everything = await memory.get_spending_summary()
    assert everything["spending"]["groceries"] == 30.00


# --- categorization helper ----------------------------------------------------

async def test_categorize_transactions_parses_fenced_json(fake_acompletion, isolated_db):
    fake_acompletion.responses.append(
        make_text_response('```json\n["food", "transport"]\n```')
    )
    result = await agent._categorize_transactions(["COFFEE", "BUS"], isolated_db)
    assert result == ["food", "transport"]


async def test_categorize_transactions_falls_back_to_other(fake_acompletion, isolated_db):
    fake_acompletion.responses.append(make_text_response("I cannot help with that."))
    result = await agent._categorize_transactions(["COFFEE", "BUS"], isolated_db)
    assert result == ["other", "other"]


async def test_categorize_transactions_constrains_ollama_output(fake_acompletion, isolated_db):
    """Milestone P (CPU half) — the ollama path sends a json_schema
    response_format matching the parsed shape: an array of category enums,
    exactly one per transaction in the batch."""
    fake_acompletion.responses.append(make_text_response('["food", "transport"]'))
    await agent._categorize_transactions(["COFFEE", "BUS"], isolated_db)
    rf = fake_acompletion.calls[0]["response_format"]
    assert rf["type"] == "json_schema"
    schema = rf["json_schema"]["schema"]
    assert schema["type"] == "array"
    assert schema["minItems"] == schema["maxItems"] == 2
    assert "food" in schema["items"]["enum"] and "income" not in schema["items"]["enum"]


# --- agent tool flow ------------------------------------------------------------

async def test_import_transactions_requires_approval(fake_acompletion, tmp_path):
    path = _write_csv(tmp_path, "Date,Description,Amount\n2026-07-01,COFFEE,-4.50\n")
    fake_acompletion.responses.append(
        make_tool_call_response("import_transactions", {"file_path": path}, call_id="call_1")
    )
    result = await agent.chat("import my transactions", session_id="test-session")
    assert result.approval is not None
    assert path in result.approval.description
    assert await memory.list_transactions() == []  # nothing imported yet


async def test_import_transactions_approved_categorizes_and_stores(fake_acompletion, tmp_path):
    path = _write_csv(tmp_path, (
        "Date,Description,Amount\n"
        "2026-07-01,COFFEE SHOP,-4.50\n"
        "2026-07-02,PAYCHECK,1200.00\n"
    ))
    fake_acompletion.responses.append(
        make_tool_call_response("import_transactions", {"file_path": path}, call_id="call_1")
    )
    result = await agent.chat("import my transactions", session_id="test-session")

    # Approval resumes: one categorization call (spending rows only), then the
    # model's final text.
    fake_acompletion.responses.append(make_text_response('["food"]'))
    fake_acompletion.responses.append(make_text_response("Imported, sir."))
    resumed = await agent.resolve_approval(result.approval.id, approved=True)

    assert resumed.reply == "Imported, sir."
    assert resumed.tools_used == ["import_transactions"]
    txns = await memory.list_transactions()
    by_desc = {t["description"]: t for t in txns}
    assert by_desc["COFFEE SHOP"]["category"] == "food"
    assert by_desc["PAYCHECK"]["category"] == "income"  # positive: no LLM call needed
