import hashlib
import json
import math
import os
import shutil
from pathlib import Path
from urllib.parse import urlsplit

from plan.rag_index import INDEX_DIRECTORY
from src.runtime_paths import read_project_env, resolve_runtime_paths

PROJECT_ROOT = Path(__file__).resolve().parent
_env = read_project_env(PROJECT_ROOT)


def _setting(name: str, default: str = "") -> str:
    return os.environ.get(name, _env.get(name, default))


RUNTIME_PATHS = resolve_runtime_paths(PROJECT_ROOT, environ={**_env, **os.environ})
_resource_root_value = _setting("MOA_RESOURCE_ROOT").strip()
RESOURCE_ROOT = Path(_resource_root_value).expanduser() if _resource_root_value else None
MOA_INPUTSPACE = str(RUNTIME_PATHS.inputspace)
MOA_TOOL_CATALOG_PATH = str(PROJECT_ROOT / "src" / "tool_catalog.json")
MOA_OUTPUTSPACE = str(RUNTIME_PATHS.outputspace)
CHROMA_PATH = _setting(
    "MOA_CHROMA_PATH",
    str(RUNTIME_PATHS.runtime / "chroma" if _setting("MOA_RUNTIME_ROOT").strip() else PROJECT_ROOT / "data" / "chroma"),
)


def _default_curated_chroma() -> Path:
    """Find the published curated index without copying large resources into this repo."""
    root = RESOURCE_ROOT or PROJECT_ROOT / "data"
    candidates = [root / INDEX_DIRECTORY, root / "chroma_v2_2", root / "chroma_v2_1"]
    return next((path for path in candidates if (path / "index_manifest.json").is_file()), candidates[0])


CURATED_CHROMA_PATH = _setting("MOA_CURATED_CHROMA_PATH").strip() or str(_default_curated_chroma())


def knowledge_paths(policy: str) -> dict[str, str]:
    """Resolve explicitly configured knowledge resources for this policy.

    Process variables take priority.  Legacy callers retain their existing
    index unless a policy profile explicitly supplies a different resource.
    """
    config_path = Path(_setting(
        "MOA_KNOWLEDGE_CONFIG", str(PROJECT_ROOT / "data" / "knowledge_config.json")))
    profile = {}
    if config_path.is_file():
        payload = json.loads(config_path.read_text(encoding="utf-8"))
        profile = payload.get("policies", {}).get(policy, {})
        if not isinstance(profile, dict):
            raise ValueError(f"Invalid knowledge profile for {policy}: {config_path}")

    def path_for(variable: str, field: str, default: str) -> str:
        explicit = _setting(variable).strip()
        if explicit:
            return explicit
        value = str(profile.get(field) or "").strip()
        if not value:
            return default
        path = Path(value).expanduser()
        return str(path if path.is_absolute() else PROJECT_ROOT / path)

    return {
        "curated_chroma_path": path_for("MOA_CURATED_CHROMA_PATH", "curated_chroma_path", CURATED_CHROMA_PATH),
        "source_review_manifest": path_for("MOA_SOURCE_REVIEW_MANIFEST", "source_review_manifest", ""),
    }


def _knowledge_file_hash(path: str) -> str:
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return "missing"


def knowledge_context(*, analysis_context: str = "expert") -> dict:
    """Resolve reviewed literature resources for an analysis run."""
    policy = "generic_only"
    resources = knowledge_paths(policy)
    manifest = Path(resources["curated_chroma_path"]) / "index_manifest.json"
    try:
        index_version = json.loads(manifest.read_text(encoding="utf-8")).get("index_version", "")
    except (OSError, ValueError, AttributeError):
        index_version = ""
    return {
        **resources, "analysis_context": analysis_context, "knowledge_policy": policy,
        "index_version": index_version,
        "index_fingerprint": _knowledge_file_hash(str(manifest)),
        "review_fingerprint": _knowledge_file_hash(resources["source_review_manifest"]),
    }


def _apply_recorded_relocations(payload: dict) -> None:
    # Preserve pinned historical resources after an explicit data relocation.
    registry_path = Path(_setting(
        "MOA_KNOWLEDGE_CONFIG", str(PROJECT_ROOT / "data" / "knowledge_config.json")))
    relocations = (json.loads(registry_path.read_text(encoding="utf-8")).get("relocated_paths", {})
                   if registry_path.is_file() else {})
    if not relocations:
        return
    for field in ("curated_chroma_path", "source_review_manifest"):
        value = payload.get(field)
        if not value:
            continue
        original = Path(value)
        if original.is_absolute():
            try:
                relative = original.relative_to(PROJECT_ROOT.resolve())
            except ValueError:
                continue
        else:
            relative = original
        for old, destination in sorted(relocations.items(), key=lambda item: len(item[0]), reverse=True):
            try:
                suffix = relative.relative_to(old)
            except ValueError:
                continue
            target = Path(destination)
            payload[field] = str((target if target.is_absolute() else PROJECT_ROOT / target) / suffix)
            break


def read_run_knowledge_context(results_dir: str | Path | None = None) -> dict:
    """C consumes the task record; missing old records fail closed to generic."""
    payload = None
    if results_dir is not None:
        try:
            payload = json.loads((Path(results_dir) / "knowledge_policy.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    if not isinstance(payload, dict) or payload.get("knowledge_policy") not in {"generic_only", "legacy"}:
        return {**knowledge_context(), "context_status": "legacy_context_unverified"}
    _apply_recorded_relocations(payload)
    fields = ("curated_chroma_path", "source_review_manifest", "index_version",
              "index_fingerprint", "review_fingerprint")
    context = {key: payload[key] for key in fields if key in payload}
    context.setdefault("curated_chroma_path", "")
    context.setdefault("source_review_manifest", "")
    context.update(analysis_context=payload.get("analysis_context") or "expert",
                   knowledge_policy="generic_only", context_status="recorded")
    if payload.get("index_fingerprint") and payload["index_fingerprint"] != _knowledge_file_hash(
            str(Path(context["curated_chroma_path"]) / "index_manifest.json")):
        raise ValueError("recorded knowledge index changed")
    if payload.get("review_fingerprint") and payload["review_fingerprint"] != _knowledge_file_hash(
            context["source_review_manifest"]):
        raise ValueError("recorded knowledge source review changed")
    return context


def prepare_knowledge_index(source: str) -> str:
    """Give Chroma its required mutable runtime copy of a published index.

    Published knowledge is immutable. Chroma initializes storage even for read
    queries, so the interactive runtime uses a content-addressed copy; source
    paragraphs, hashes and the review manifest are not rewritten.

    Empty configuration is returned untouched for the retrieval layer to report,
    and a source that contains (or is) the runtime copy root is rejected before
    any traversal so a rerun can never recursively copy its own output.
    """
    if not source or not str(source).strip():
        return source  # normal retrieval boundary reports a missing resource
    root = Path(source)
    if not root.is_dir():
        return source  # normal retrieval boundary reports a missing resource
    destination_root = (RUNTIME_PATHS.runtime / "knowledge_index").resolve()
    resolved_root = root.resolve()
    if resolved_root.is_relative_to(destination_root) or destination_root.is_relative_to(resolved_root):
        raise ValueError(
            f"knowledge index source {root} overlaps runtime copy root {destination_root}")
    files = sorted(path for path in root.rglob("*") if path.is_file())
    digest = hashlib.sha256()
    for path in files:
        digest.update(str(path.relative_to(root)).encode("utf-8"))
        with path.open("rb") as handle:
            for block in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(block)
    target = RUNTIME_PATHS.runtime / "knowledge_index" / digest.hexdigest()
    if not target.is_dir():
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(root, target)
    return str(target)


# ── LLM 配置（机密放在 .env，不入库）──
try:
    MOA_REFERENCE_MAX_CHARS = int(
        os.environ.get("MOA_REFERENCE_MAX_CHARS") or _env.get("MOA_REFERENCE_MAX_CHARS") or "120000")
except ValueError as exc:
    raise ValueError("MOA_REFERENCE_MAX_CHARS must be a positive integer") from exc
if MOA_REFERENCE_MAX_CHARS <= 0:
    raise ValueError("MOA_REFERENCE_MAX_CHARS must be a positive integer")

# 优先级：系统环境变量 > .env 文件 > 默认值

def model_service(*sources, require_key=True):
    """按优先级从低到高应用设置。换服务时不继承上一个服务的密钥。"""
    url = key = ""
    for address, credential in sources:
        address = (address or "").strip().rstrip("/")
        if address and address != url:
            url, key = address, ""
        key = (credential or "").strip() or key
    if require_key and url and not key:
        raise ValueError("Explicit model endpoint requires a matching API key")
    return url, key


DEEPSEEK_BASE_URL, DEEPSEEK_API_KEY = model_service(
    (_env.get("DEEPSEEK_BASE_URL") or "https://api.deepseek.com", _env.get("DEEPSEEK_API_KEY")),
    (os.getenv("DEEPSEEK_BASE_URL"), os.getenv("DEEPSEEK_API_KEY")),
    require_key=False,
)
DEEPSEEK_MODEL = (os.environ.get("DEEPSEEK_MODEL") or _env.get(
    "DEEPSEEK_MODEL") or "deepseek-reasoner")
_planning_model_config_path = PROJECT_ROOT / "data" / "planning_model_config.json"
_planning_model_settings = (json.loads(_planning_model_config_path.read_text(encoding="utf-8"))
                            if _planning_model_config_path.is_file() else {})


def _load_planning_harness_profile(profile):
    """Resolve an explicitly selected existing profile without copying secrets."""
    if profile is None:
        return {}
    if (not isinstance(profile, dict)
            or set(profile) != {"settings_path", "credentials_path"}
            or not all(isinstance(value, str) and value for value in profile.values())):
        raise ValueError("planning harness_profile requires settings_path and credentials_path")
    import yaml

    settings = yaml.safe_load(Path(profile["settings_path"]).expanduser().read_text(encoding="utf-8"))
    selected = settings["agent-default-model"]
    provider = settings["llm-pi-ai"]["providers"][selected["provider"]]
    if provider.get("api") != "openai-completions":
        raise ValueError("planning harness provider must use openai-completions")
    model = selected["model"]
    base_url = provider["baseURL"]
    if not isinstance(model, str) or not model or not isinstance(base_url, str):
        raise ValueError("planning harness model and baseURL must be nonempty strings")
    parsed = urlsplit(base_url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("planning harness baseURL must be an HTTP endpoint")
    key_name = provider["apiKeyEnv"]
    api_key = os.environ.get(key_name)
    if not api_key:
        credentials = yaml.safe_load(Path(profile["credentials_path"]).expanduser().read_text(encoding="utf-8"))
        api_key = credentials.get(key_name) if isinstance(credentials, dict) else None
    if not isinstance(api_key, str) or not api_key:
        raise ValueError("planning harness credential reference could not be resolved")
    return {"model": model, "base_url": base_url, "api_key": api_key,
            "conversation_header": ("x-opencode-session" if parsed.scheme == "https"
                and parsed.hostname == "opencode.ai"
                and (parsed.path == "/zen/go" or parsed.path.startswith("/zen/go/")) else None)}


_planning_transport = _load_planning_harness_profile(_planning_model_settings.get("harness_profile"))
MOA_PLANNING_BASE_URL = _planning_transport.get("base_url", DEEPSEEK_BASE_URL)
MOA_PLANNING_API_KEY = _planning_transport.get("api_key", DEEPSEEK_API_KEY)
MOA_PLANNING_CONVERSATION_HEADER = _planning_transport.get("conversation_header")
_planning_models = _planning_model_settings.get("models_by_provider", {})
if not isinstance(_planning_models, dict) or any(not isinstance(v, str) for v in _planning_models.values()):
    raise ValueError("planning_model_config.json models_by_provider must map provider hosts to model names")
MOA_PLANNING_MODEL = (os.environ.get("MOA_PLANNING_MODEL") or _env.get(
    "MOA_PLANNING_MODEL") or _planning_transport.get("model")
    or _planning_models.get(urlsplit(MOA_PLANNING_BASE_URL).hostname)
    or DEEPSEEK_MODEL)
try:
    MOA_PLANNING_MAX_TOKENS = int(
        os.environ.get("MOA_PLANNING_MAX_TOKENS") or _env.get("MOA_PLANNING_MAX_TOKENS") or "65536")
except ValueError as exc:
    raise ValueError("MOA_PLANNING_MAX_TOKENS must be a positive integer") from exc
if MOA_PLANNING_MAX_TOKENS <= 0:
    raise ValueError("MOA_PLANNING_MAX_TOKENS must be a positive integer")
MOA_PLANNING_REQUEST_OPTIONS_BY_MODEL = _planning_model_settings.get("request_options_by_model", {})
if not isinstance(MOA_PLANNING_REQUEST_OPTIONS_BY_MODEL, dict):
    raise ValueError("request_options_by_model must be an object")
for _planning_options in MOA_PLANNING_REQUEST_OPTIONS_BY_MODEL.values():
    if (not isinstance(_planning_options, dict)
            or set(_planning_options) - {"enable_thinking", "thinking_budget", "thinking", "reasoning_effort"}
            or ("enable_thinking" in _planning_options and not isinstance(_planning_options["enable_thinking"], bool))
            or ("thinking" in _planning_options and _planning_options["thinking"] not in
                ({"type": "enabled"}, {"type": "disabled"}))
            or ("reasoning_effort" in _planning_options and _planning_options["reasoning_effort"] not in
                {"low", "medium", "high"})
            or ("thinking_budget" in _planning_options and
                (isinstance(_planning_options["thinking_budget"], bool)
                 or not isinstance(_planning_options["thinking_budget"], int)
                 or _planning_options["thinking_budget"] <= 0))):
        raise ValueError("invalid model-specific planning request options")
_planning_roles = _planning_model_settings.get("roles", {})
_PLANNING_ROLE_NAMES = ("knowledge", "core_planner", "scientific_reviewer", "visualization_report",
                       "single_step_decision")
if not isinstance(_planning_roles, dict) or set(_planning_roles) - set(_PLANNING_ROLE_NAMES):
    raise ValueError("planning_model_config.json roles must contain only supported role names")
_PLANNING_ROLE_ENV_SUFFIX = {
    "knowledge": "KNOWLEDGE", "core_planner": "CORE_PLANNER",
    "scientific_reviewer": "SCIENTIFIC_REVIEWER", "visualization_report": "VISUALIZATION_REPORT",
    "single_step_decision": "SINGLE_STEP_DECISION",
}


def planning_role_config(role: str) -> dict:
    """Resolve one planning role using environment > .env > JSON > global defaults."""
    if role not in _PLANNING_ROLE_NAMES:
        raise ValueError(f"unknown planning role: {role}")
    configured = _planning_roles.get(role, {})
    if not isinstance(configured, dict):
        raise ValueError(f"planning role {role} must be an object")
    allowed = {"model", "max_tokens", "context_budget_chars", "temperature", "request_options"}
    if set(configured) - allowed:
        raise ValueError(f"invalid planning role keys for {role}: {sorted(set(configured) - allowed)}")
    suffix = _PLANNING_ROLE_ENV_SUFFIX[role]

    def setting(name, default, parser=lambda value: value):
        env_name = "CONTEXT_BUDGET" if name == "CONTEXT_BUDGET_CHARS" else name
        key = f"MOA_PLANNING_{env_name}_{suffix}"
        value = os.environ.get(key)
        if value is None:
            value = _env.get(key)
        if value is None:
            value = configured.get(name.lower())
        if value is None:
            value = default
        try:
            return parser(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"invalid {key} for planning role {role}") from exc

    def integer(value):
        if isinstance(value, bool) or not isinstance(value, (int, str)):
            raise ValueError("expected an integer")
        return int(value)

    def number(value):
        if isinstance(value, bool):
            raise ValueError("expected a finite number")
        parsed = float(value)
        if not math.isfinite(parsed):
            raise ValueError("expected a finite number")
        return parsed

    def model_name(value):
        if not isinstance(value, str) or not value.strip():
            raise ValueError("expected a nonempty model name")
        return value.strip()

    max_tokens = setting("MAX_TOKENS", MOA_PLANNING_MAX_TOKENS, integer)
    context_budget = setting("CONTEXT_BUDGET_CHARS", 524288, integer)
    temperature = setting("TEMPERATURE", TEMPERATURE, number)
    model = setting("MODEL", MOA_PLANNING_MODEL, model_name)
    if max_tokens <= 0 or context_budget <= 0 or not math.isfinite(temperature) or temperature < 0:
        raise ValueError(f"planning role {role} limits and temperature must be nonnegative")
    options = configured.get("request_options", {})
    if (not isinstance(options, dict)
            or set(options) - {"enable_thinking", "thinking_budget", "thinking", "reasoning_effort"}
            or ("enable_thinking" in options and not isinstance(options["enable_thinking"], bool))
            or ("thinking" in options and options["thinking"] not in ({"type": "enabled"}, {"type": "disabled"}))
            or ("reasoning_effort" in options and options["reasoning_effort"] not in {"low", "medium", "high"})
            or ("thinking_budget" in options and (isinstance(options["thinking_budget"], bool)
                or not isinstance(options["thinking_budget"], int) or options["thinking_budget"] <= 0))):
        raise ValueError(f"planning role {role} request_options must be an object")
    model_options = MOA_PLANNING_REQUEST_OPTIONS_BY_MODEL.get(model, {})
    return {
        "model": model,
        "max_tokens": max_tokens,
        "context_budget_chars": context_budget,
        "temperature": temperature,
        "request_options": {**model_options, **options},
    }


TEMPERATURE = float(os.environ.get("TEMPERATURE") or _env.get("TEMPERATURE") or "0.3")

# 执行 Agent 使用通用 OpenAI 兼容变量；共享传输，规划模型可独立覆盖。
# Record which settings were supplied by the caller before exporting legacy defaults.
LLM_DEFAULTED_FIELDS = frozenset(
    name for name in ("LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL_ID") if name not in os.environ
)
_llm_url, _llm_key = model_service(
    (DEEPSEEK_BASE_URL, DEEPSEEK_API_KEY),
    (_env.get("LLM_BASE_URL"), _env.get("LLM_API_KEY")),
    (os.getenv("LLM_BASE_URL"), os.getenv("LLM_API_KEY")),
    require_key=False,
)
if _llm_key:
    os.environ.setdefault("LLM_API_KEY", _llm_key)
os.environ.setdefault("LLM_BASE_URL", _llm_url)
os.environ.setdefault("LLM_MODEL_ID", _env.get("LLM_MODEL_ID") or DEEPSEEK_MODEL)
os.environ.setdefault(
    "LLM_TIMEOUT",
    os.environ.get("LLM_TIMEOUT") or _env.get("LLM_TIMEOUT") or "600",
)


def report_model_options(*, model=None, api_key=None, base_url=None, override):
    """C 默认跟随规划服务。通用设置、本次请求、客户端参数依次优先。"""
    def explicit(name, default):
        value = os.getenv(name, "").strip()
        return "" if name in LLM_DEFAULTED_FIELDS and value == default else value

    url, key = model_service(
        (MOA_PLANNING_BASE_URL, MOA_PLANNING_API_KEY),
        (_env.get("MOA_PLANNING_BASE_URL"), _env.get("MOA_PLANNING_API_KEY")),
        (os.getenv("MOA_PLANNING_BASE_URL"), os.getenv("MOA_PLANNING_API_KEY")),
        (_env.get("LLM_BASE_URL"), _env.get("LLM_API_KEY")),
        (explicit("LLM_BASE_URL", DEEPSEEK_BASE_URL), explicit("LLM_API_KEY", DEEPSEEK_API_KEY)),
        (override.get("base_url"), override.get("api_key")),
        (base_url, api_key),
    )
    planning_url = (_setting("MOA_PLANNING_BASE_URL") or MOA_PLANNING_BASE_URL).strip().rstrip("/")
    default_model = ((_setting("MOA_PLANNING_MODEL") or MOA_PLANNING_MODEL)
                     if url == planning_url else _planning_models.get(urlsplit(url).hostname, DEEPSEEK_MODEL))
    selected = ((model or "").strip() or override.get("model")
                or explicit("LLM_MODEL_ID", DEEPSEEK_MODEL)
                or _env.get("LLM_MODEL_ID", "").strip() or default_model)
    return dict(model=selected, api_key=key, base_url=url)
