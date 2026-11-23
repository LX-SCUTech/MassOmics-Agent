from pathlib import Path


def test_unified_agent_entry_enables_agent_c_literature(monkeypatch):
    source = Path(__file__).resolve().parents[1] / "agent_a.py"
    text = source.read_text(encoding="utf-8")
    assert "use_literature=True" in text
