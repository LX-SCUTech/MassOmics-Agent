"""Role-scoped text completion, bounded JSON output and transport auditing."""
from __future__ import annotations

import inspect
import json
from copy import deepcopy

import config as cfg
from src.llm_security import model_request_errors

JSON_OUTPUT_CONTRACT = ('Return exactly one JSON object per reply. Never output multiple JSON values, '
                        'prose before or after the JSON, or markdown code fences.')


def json_error_diagnostic(content, cleaned, error):
    """Describe invalid output without retaining any response text."""
    diagnostic = {'response_len': len(content), 'parsed_text_len': len(cleaned),
                  'is_empty': not content.strip(), 'has_code_fence': '```' in content,
                  'error_pos': error.pos, 'error_msg': error.msg}
    try:
        _, end = json.JSONDecoder().raw_decode(cleaned)
    except json.JSONDecodeError:
        return diagnostic
    remaining = cleaned[end:].lstrip()
    if remaining:
        char = remaining[0]
        category = {'{': 'object_start', '[': 'array_start', '"': 'quote', '`': 'backtick'}.get(char)
        diagnostic.update(remaining_len=len(remaining), remaining_first_char_category=(
            category or ('letter' if char.isalpha() else 'digit' if char.isdigit() else 'other')))
    return diagnostic


class PlanningOutputTruncatedError(RuntimeError):
    """The provider exhausted its output budget on three consecutive candidates."""


def invoke_completion(completion, messages, **options):
    """Pass supported keyword arguments without retrying exceptions from the callback."""
    try:
        signature = inspect.signature(completion)
    except (TypeError, ValueError):
        return completion(messages)
    variadic = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in signature.parameters.values())
    kwargs = {key: value for key, value in options.items()
              if variadic or (key in signature.parameters and signature.parameters[key].kind
                              in {inspect.Parameter.KEYWORD_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD})}
    return completion(messages, **kwargs)


def request_role_completion(client, **request):
    """命令行 A 和 B 都保留结束原因，让 ask 识别语法完整但已截断的 JSON。"""
    with model_request_errors():
        response = client.chat.completions.create(**request)
        choice = response.choices[0]
        usage = getattr(response, 'usage', None)
        return {'content': choice.message.content or '',
                'finish_reason': getattr(choice, 'finish_reason', None),
                'model': getattr(response, 'model', request['model']),
                'usage': usage.model_dump() if hasattr(usage, 'model_dump') else usage}


def unpack_response(response):
    if isinstance(response, str):
        return response, {}
    if isinstance(response, dict) and isinstance(response.get('content'), str):
        return response['content'], {key: deepcopy(response.get(key))
                                     for key in ('finish_reason', 'usage', 'model')}
    raise TypeError('completion must return str or a response object with string content')


class BasePlanningAgent:
    role = ''
    allowed_fields: frozenset[str] = frozenset()
    system_prompt = 'Return exactly one JSON object. Use only the supplied facts and admitted evidence.'

    def __init__(self, completion, *, audit=None, attempts=None, audit_filter=None):
        self.completion = completion
        self.audit = audit if audit is not None else []
        self.attempts = attempts if attempts is not None else []
        self.audit_filter = audit_filter or deepcopy

    def context(self, inputs):
        return {key: deepcopy(value) for key, value in inputs.items() if key in self.allowed_fields}

    def ask(self, inputs, *, instruction='', validator=None, system_prompt=None):
        settings = cfg.planning_role_config(self.role)
        context = self.context(inputs)
        body = json.dumps(context, ensure_ascii=False, default=str)
        if len(body) > settings['context_budget_chars']:
            diagnostic = {'actual_chars': len(body), 'budget_chars': settings['context_budget_chars'],
                          'field_value_chars': {key: len(json.dumps(value, ensure_ascii=False, default=str))
                                                for key, value in context.items()}}
            record = {'agent_role': self.role, 'status': 'context_budget_exceeded',
                      'context_diagnostic': diagnostic}
            self.attempts.append(deepcopy(record))
            self.audit.append(deepcopy(record))
            fields = ', '.join(f'{key}={length}' for key, length in diagnostic['field_value_chars'].items())
            raise ValueError(f'{self.role} context exceeds configured context_budget_chars: '
                             f'actual_chars={len(body)}, budget_chars={settings["context_budget_chars"]}, '
                             f'field_value_chars=({fields})')
        prompt = self.system_prompt if system_prompt is None else system_prompt
        original = [{'role': 'system', 'content': JSON_OUTPUT_CONTRACT + '\n' + prompt
                     + ('\n' + instruction if instruction else '')},
                    {'role': 'user', 'content': body}]
        last = None
        for attempt in range(3):
            messages = deepcopy(original)
            if last:
                messages.append({'role': 'user', 'content': last})
            row = {'agent_role': self.role, 'candidate_attempt': attempt + 1,
                   'model': settings['model'], 'max_tokens': settings['max_tokens'],
                   'temperature': settings['temperature'], 'messages': self.audit_filter(messages)}
            self.audit.append(row)
            record = {'agent_role': self.role, 'candidate_attempt': attempt + 1,
                      'truncation_detected': False}
            self.attempts.append(record)
            try:
                response = invoke_completion(self.completion, messages, max_tokens=settings['max_tokens'],
                                             temperature=settings['temperature'], model=settings['model'], role=self.role)
                content, metadata = unpack_response(response)
            except Exception as exc:
                record.update(status='request_failed', error_type=type(exc).__name__)
                raise
            row.update(metadata)
            truncated = metadata.get('finish_reason') == 'length'
            row['truncation_detected'] = truncated
            record['truncation_detected'] = truncated
            if truncated:
                record['status'] = 'truncated'
                if attempt == 2:
                    raise PlanningOutputTruncatedError(f'{self.role}: output truncated after 3 attempts')
                last = 'Previous output was truncated. Shorten the prose and return one complete JSON object.'
                continue
            try:
                cleaned = content.strip()
                result = json.loads(cleaned)
                if not isinstance(result, dict):
                    raise ValueError('expected one JSON object')
                if validator:
                    result = validator(result)
                record['status'] = 'validated'
                return result
            except (ValueError, TypeError) as exc:
                if callable(getattr(exc, 'errors', None)):
                    detail = json.dumps(exc.errors(include_input=False, include_context=False,
                                                   include_url=False), ensure_ascii=False)
                else:
                    detail = str(exc)
                record.update(status='rejected', error=detail)
                if isinstance(exc, json.JSONDecodeError):
                    record['json_diagnostic'] = json_error_diagnostic(content, cleaned, exc)
                if attempt == 2:
                    raise
                last = 'Correct this JSON/schema error without changing unrelated facts: ' + detail
                if isinstance(exc, json.JSONDecodeError):
                    last += '\n' + JSON_OUTPUT_CONTRACT + ' For action requests, select exactly one action.'
        raise RuntimeError('unreachable planning attempt state')
