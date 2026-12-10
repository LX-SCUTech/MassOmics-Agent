import config
import pytest


def test_role_config_inherits_global_values_and_supports_json_overrides(monkeypatch):
    monkeypatch.setattr(config, "_planning_roles", {
        "knowledge": {"model": "json-model", "max_tokens": 9000,
                      "context_budget_chars": 45000, "temperature": 0.1,
                      "request_options": {"reasoning_effort": "low"}},
    })
    monkeypatch.setattr(config, "MOA_PLANNING_MODEL", "global-model")
    monkeypatch.setattr(config, "MOA_PLANNING_MAX_TOKENS", 65536)
    monkeypatch.setattr(config, "TEMPERATURE", 0.3)
    monkeypatch.setattr(config, "_env", {})

    assert config.planning_role_config("knowledge") == {
        "model": "json-model", "max_tokens": 9000, "context_budget_chars": 45000,
        "temperature": 0.1, "request_options": {"reasoning_effort": "low"},
    }
    assert config.planning_role_config("core_planner") == {
        "model": "global-model", "max_tokens": 65536, "context_budget_chars": 524288,
        "temperature": 0.3, "request_options": {},
    }


def test_role_config_precedence_environment_then_dotenv_then_json(monkeypatch):
    monkeypatch.setattr(config, "_planning_roles", {
        "core_planner": {"model": "json-model", "max_tokens": 12000},
    })
    monkeypatch.setattr(config, "_env", {
        "MOA_PLANNING_MODEL_CORE_PLANNER": "dotenv-model",
        "MOA_PLANNING_MAX_TOKENS_CORE_PLANNER": "16000",
    })
    monkeypatch.setenv("MOA_PLANNING_MAX_TOKENS_CORE_PLANNER", "20000")

    result = config.planning_role_config("core_planner")
    assert result["model"] == "dotenv-model"
    assert result["max_tokens"] == 20000


def test_role_config_rejects_invalid_role_and_limits(monkeypatch):
    import pytest

    with pytest.raises(ValueError, match="unknown planning role"):
        config.planning_role_config("invented")
    monkeypatch.setattr(config, "_planning_roles", {"knowledge": {"max_tokens": 0}})
    with pytest.raises(ValueError, match="limits"):
        config.planning_role_config("knowledge")


@pytest.mark.parametrize("field,value", [
    ("max_tokens", True), ("max_tokens", 2.5), ("context_budget_chars", False),
    ("context_budget_chars", 100.5), ("temperature", float("nan")),
    ("temperature", float("inf")), ("temperature", True),
    ("model", ""), ("model", "   "), ("model", 3),
])
def test_role_config_rejects_lossy_or_nonfinite_values(monkeypatch, field, value):
    monkeypatch.setattr(config, "_planning_roles", {"knowledge": {field: value}})
    monkeypatch.setattr(config, "_env", {})
    with pytest.raises(ValueError):
        config.planning_role_config("knowledge")


def test_role_request_options_inherit_selected_model_and_override_only_supplied_keys(monkeypatch):
    monkeypatch.setattr(config, "_planning_roles", {"knowledge": {
        "model": "role-model", "request_options": {"reasoning_effort": "high"}}})
    monkeypatch.setattr(config, "_env", {})
    monkeypatch.setattr(config, "MOA_PLANNING_REQUEST_OPTIONS_BY_MODEL", {
        "role-model": {"enable_thinking": True, "reasoning_effort": "low"}})
    assert config.planning_role_config("knowledge")["request_options"] == {
        "enable_thinking": True, "reasoning_effort": "high"}
