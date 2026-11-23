"""Offline proposed response-boundary checks; no live API or main execution."""
import json
from types import SimpleNamespace

from PIL import Image
import pytest

from agent_c.figure_vision import describe_figure_image
from agent_c.plotting.web_llm import WebLLMClient
from src.llm_client import LLM_Client


VALID = {"visible_patterns": ["Two coloured groups overlap."], "group_separation": "overlap",
         "notable_features": "x/y axes", "interpretation_boundary": "No significance test inferred.",
         "confidence": .8}


def image(tmp_path):
    p = tmp_path / "test.png"
    Image.new("RGB", (32, 32), "white").save(p)
    return p


class Answers:
    def __init__(self, answers):
        self.answers, self.calls = list(answers), 0

    def think_complete(self, *args, **kwargs):
        self.calls += 1
        answer = self.answers[min(self.calls - 1, len(self.answers) - 1)]
        if isinstance(answer, Exception):
            raise answer
        return answer


def test_provider_request_rejection_is_not_reported_as_bad_json(tmp_path):
    class RequestRejected(Exception):
        status_code = 400
        body = {"error": {"code": "invalid_parameter_error", "type": "invalid_request_error"}}

    calls = []

    def reject(**kwargs):
        calls.append(kwargs)
        raise RequestRejected("HTTP 400: provided image URL rejected")

    inner = LLM_Client.__new__(LLM_Client)
    inner.model = "offline-only"
    inner.client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=reject)))
    wrapper = WebLLMClient.__new__(WebLLMClient)
    wrapper._client = inner
    wrapper.model = inner.model
    result = describe_figure_image(image(tmp_path), llm_client=wrapper)
    assert "400" in result["error"]
    assert "未返回有效 JSON" not in result["error"]
    assert len(calls) == 1
    assert "raise_on_error" not in calls[0]
    assert result["failure_kind"] == "request"
    assert len(result["audit"]["attempts"]) == 1
    metadata = result["audit"]["attempts"][0]["error"]
    assert metadata["type"] == "RequestRejected" and metadata["status_code"] == 400
    assert metadata["body"]["code"] == "invalid_parameter_error"


def test_complete_but_wrong_json_schema_does_not_fake_observation(tmp_path):
    client = Answers(['{"unrelated": "not a visual observation"}'])
    result = describe_figure_image(image(tmp_path), llm_client=client)
    assert result.get("error")
    assert client.calls <= 2


def test_successful_format_repair_is_bounded_and_uses_real_response(tmp_path):
    client = Answers(["not JSON", json.dumps(VALID)])
    result = describe_figure_image(image(tmp_path), llm_client=client)
    assert result.get("visible_patterns") == VALID["visible_patterns"]
    assert client.calls == 2


def test_valid_fenced_observation_is_accepted_once(tmp_path):
    client = Answers(["```json\n" + json.dumps(VALID) + "\n```"])
    result = describe_figure_image(image(tmp_path), llm_client=client)
    assert result["visible_patterns"] == VALID["visible_patterns"]
    assert client.calls == 1


def test_visual_significance_claim_uses_existing_bounded_repair(tmp_path):
    invalid = {**VALID, "visible_patterns": ["Near-white colour means differences are not significant."]}
    client = Answers([json.dumps(invalid), json.dumps(VALID)])
    result = describe_figure_image(image(tmp_path), llm_client=client)
    assert client.calls == 2
    assert result["visible_patterns"] == VALID["visible_patterns"]
    assert "significance" in result["audit"]["attempts"][0]["error"]


def test_repeated_unsupported_visual_inference_is_not_report_prose(tmp_path):
    from agent_c.figure_vision import format_vision_markdown

    invalid = {**VALID, "group_separation": "颜色接近白色，所以差异不显著。"}
    client = Answers([json.dumps(invalid)])
    result = describe_figure_image(image(tmp_path), llm_client=client)
    assert result.get("error")
    assert client.calls == 2
    assert format_vision_markdown(result) == ""


def test_transport_failure_remains_explicit_without_format_retry(tmp_path):
    client = Answers([TimeoutError("offline transport timeout")])
    result = describe_figure_image(image(tmp_path), llm_client=client)
    assert "timeout" in result["error"]
    assert client.calls == 1


def test_empty_output_never_becomes_an_observation(tmp_path):
    client = Answers([""])
    result = describe_figure_image(image(tmp_path), llm_client=client)
    assert result.get("error")
    assert not result.get("visible_patterns")
    assert client.calls <= 2


@pytest.mark.parametrize("invalid", [b"not PNG", b""])
def test_invalid_image_is_rejected_before_provider_call(tmp_path, invalid):
    p = tmp_path / "invalid.png"
    p.write_bytes(invalid)
    client = Answers([json.dumps(VALID)])
    result = describe_figure_image(p, llm_client=client)
    assert result["failure_kind"] == "image_input"
    assert client.calls == 0


def test_format_repair_failure_retains_both_attempts_and_true_category(tmp_path):
    client = Answers(["not JSON", "still not JSON"])
    result = describe_figure_image(image(tmp_path), llm_client=client)
    assert result["failure_kind"] == "json_format"
    assert client.calls == 2
    assert [x["status"] for x in result["audit"]["attempts"]] == ["failed", "failed"]
    assert result["audit"]["attempts"][0]["request_fingerprint"] != result["audit"]["attempts"][1]["request_fingerprint"]
    assert "not JSON" not in json.dumps(result)


@pytest.mark.parametrize("field,value", [("visible_patterns", "wrong"), ("confidence", "0.8"),
                                       ("confidence", 2), ("group_separation", None)])
def test_schema_types_and_ranges_do_not_silently_pass(tmp_path, field, value):
    invalid = {**VALID, field: value}
    client = Answers([json.dumps(invalid)])
    result = describe_figure_image(image(tmp_path), llm_client=client)
    assert result["failure_kind"] == "schema"
    assert client.calls == 2


def test_default_client_contract_and_strict_exception_preserve_safe_metadata(capsys):
    class Rejected(Exception):
        status_code = 400
        body = {"error": {"code": "invalid_parameter_error", "message":
                "bad image data:image/png;base64,QUJDREVGRw== Bearer top_secret"},
                "reasoning_content": "private_reasoning", "api_key": "private_key"}

    calls = []

    def reject(**kwargs):
        calls.append(kwargs)
        raise Rejected("raw secret body is not the public error summary")

    inner = LLM_Client.__new__(LLM_Client)
    inner.model = "offline-only"
    inner.client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=reject)))
    assert inner.think([]) is None
    with pytest.raises(Rejected):
        inner.think([], raise_on_error=True)
    assert "raise_on_error" not in calls[0]
    serialized = json.dumps(inner.last_response_metadata) + capsys.readouterr().out
    assert inner.last_response_metadata["error"]["status_code"] == 400
    for private in ("QUJDREVGRw==", "top_secret", "private_reasoning", "private_key"):
        assert private not in serialized


def test_stream_usage_and_finish_metadata_do_not_expose_reasoning(capsys):
    calls = []
    chunks = [SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(
        content=json.dumps(VALID), reasoning_content="private_reasoning"), finish_reason=None)], usage=None),
        SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=None), finish_reason="stop")], usage=None),
        SimpleNamespace(choices=[], usage=SimpleNamespace(prompt_tokens=2, completion_tokens=3, total_tokens=5))]

    def create(**kwargs):
        calls.append(kwargs)
        return iter(chunks)

    inner = LLM_Client.__new__(LLM_Client)
    inner.model = "offline-only"
    inner.client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    wrapper = WebLLMClient.__new__(WebLLMClient)
    wrapper._client, wrapper.model = inner, inner.model
    assert json.loads(wrapper.think_complete([], max_tokens=2048)) == VALID
    assert "max_tokens" not in calls[0]  # Preserve the historical applied provider-default budget.
    metadata = wrapper.last_response_metadata
    assert metadata["token_budget"] == {"requested": 2048, "applied": None, "status": "legacy_not_applied"}
    assert metadata["finish_reason"] == "stop"
    assert metadata["usage"]["total_tokens"] == 5
    assert metadata["reasoning_channel_seen"] is True
    assert "private_reasoning" not in json.dumps(metadata) + capsys.readouterr().out


def test_valid_observations_are_unchanged_and_audit_contains_no_image_payload(tmp_path):
    result = describe_figure_image(image(tmp_path), llm_client=Answers([json.dumps(VALID)]))
    assert {key: result[key] for key in VALID} == VALID
    assert result["audit"]["image"]["mime"] == "image/png"
    assert result["audit"]["image"]["width"] == 32
    assert len(result["audit"]["image"]["sha256"]) == 64
    assert "base64" not in json.dumps(result["audit"])


def test_existing_string_array_notable_features_stays_a_valid_observation(tmp_path):
    valid = {**VALID, "notable_features": ["Axis labels", "Two group colours"]}
    client = Answers([json.dumps(valid)])
    result = describe_figure_image(image(tmp_path), llm_client=client)
    assert result["notable_features"] == valid["notable_features"]
    assert client.calls == 1


def test_report_insights_error_path_uses_the_same_safe_summary(tmp_path):
    from agent_c.report_insights import generate_report_insights

    class RequestRejected(Exception):
        status_code = 400
        body = {"error": {"code": "invalid_parameter_error", "message": "provided URL rejected"},
                "request": {"api_key": "private_key", "image": "private_base64"}}

    client = Answers([RequestRejected("private_key private_base64")])
    result = generate_report_insights(plan={"objective": "offline error boundary"},
        inventory={"results_dir": str(tmp_path), "files": []}, figures=[],
        llm_client=client, use_literature=False)
    assert "400" in result["error"]
    assert "private_key" not in result["error"]
    assert "private_base64" not in result["error"]
    assert client.calls == 1
