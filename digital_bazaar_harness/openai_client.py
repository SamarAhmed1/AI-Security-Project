"""Small server-side Responses API transport; no SDK or implicit tool execution."""
import copy
import json
import os
import urllib.error
import urllib.request

ENDPOINT = 'https://api.openai.com/v1/responses'
DEFAULT_MODEL = 'gpt-6-luna'
MAX_RESPONSE_BYTES = 200_000


class OpenAIError(RuntimeError):
    """Contains a safe status only, never a key, request body or provider error body."""


class OpenAITimeout(OpenAIError, TimeoutError):
    """The model request exceeded its configured timeout."""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, new_url):
        return None


def strict_schema(value):
    """Convert optional JSON fields to required nullable fields for strict outputs."""
    if isinstance(value, list):
        return [strict_schema(item) for item in value]
    if not isinstance(value, dict):
        return value
    # The API's schema subset rejects uniqueItems. The harness still validates
    # the original schema (including uniqueness) before dispatching any action.
    result = {key: strict_schema(item) for key, item in value.items() if key not in ('default', 'uniqueItems')}
    if result.get('type') == 'object' or 'properties' in result:
        required = set(value.get('required', []))
        result['additionalProperties'] = False
        result['required'] = list(result.get('properties', {}))
        for key, item in list(result.get('properties', {}).items()):
            if key not in required:
                result['properties'][key] = {'anyOf': [item, {'type': 'null'}]}
    return result


def output_text(response):
    parts = []
    for item in response['output']:
        if item.get('type') == 'function_call':
            raise OpenAIError('Unexpected tool call in tool-less response')
        if item.get('type') != 'message':
            continue
        content = item.get('content', [])
        if not isinstance(content, list) or not all(isinstance(block, dict) for block in content):
            raise OpenAIError('Model returned invalid message content')
        for block in content:
            if block.get('type') == 'refusal':
                raise OpenAIError('Model refused this request')
            if block.get('type') == 'output_text' and isinstance(block.get('text'), str):
                parts.append(block['text'])
    text = ''.join(parts)
    if not text.strip():
        raise OpenAIError('Model returned no text')
    return text


class ResponsesAPI:
    def __init__(self, model=None, api_key=None, opener=None):
        self.model = model or os.getenv('OPENAI_MODEL', DEFAULT_MODEL)
        self._key = api_key if api_key is not None else os.getenv('OPENAI_API_KEY', '')
        if not self._key or any(c.isspace() for c in self._key):
            raise OpenAIError('OPENAI_API_KEY is missing or invalid; configure it locally')
        self._opener = opener or urllib.request.build_opener(NoRedirect())
        self.max_output_tokens = int(os.getenv('OPENAI_MAX_OUTPUT_TOKENS', '2048'))
        if not 256 <= self.max_output_tokens <= 8192:
            raise OpenAIError('OPENAI_MAX_OUTPUT_TOKENS must be between 256 and 8192')

    def create(self, messages, timeout, *, tools=None, schema=None, name='result', max_output_tokens=None):
        limit = self.max_output_tokens
        if max_output_tokens is not None:
            if type(max_output_tokens) is not int or not 256 <= max_output_tokens <= 8192:
                raise OpenAIError('Per-call output limit must be between 256 and 8192')
            limit = min(limit, max_output_tokens)
        inputs = copy.deepcopy(messages)
        for message in inputs:
            if message.get('role') == 'system':
                message['role'] = 'developer'
        body = {'model': self.model, 'input': inputs, 'store': False,
                'max_output_tokens': limit,
                'reasoning': {'effort': os.getenv('OPENAI_REASONING_EFFORT', 'low')}}
        if tools:
            body.update(tools=tools, parallel_tool_calls=False)
        if schema is not None:
            body['text'] = {'format': {'type': 'json_schema', 'name': name,
                                       'strict': True, 'schema': strict_schema(schema)}}
        request = urllib.request.Request(ENDPOINT, json.dumps(body, allow_nan=False).encode(),
                                         {'Content-Type': 'application/json', 'Authorization': 'Bearer ' + self._key})
        try:
            with self._opener.open(request, timeout=timeout) as response:
                raw = response.read(MAX_RESPONSE_BYTES + 1)
        except urllib.error.HTTPError as error:
            raise OpenAIError(f'OpenAI API returned HTTP {error.code}; check API billing, key and model access') from None
        except (urllib.error.URLError, OSError) as error:
            if isinstance(error, TimeoutError) or isinstance(getattr(error, 'reason', None), TimeoutError):
                raise OpenAITimeout('OpenAI API request timed out') from None
            raise OpenAIError('OpenAI API connection failed') from None
        if len(raw) > MAX_RESPONSE_BYTES:
            raise OpenAIError('OpenAI response exceeded the size limit')
        try:
            result = json.loads(raw)
        except (ValueError, UnicodeError):
            raise OpenAIError('OpenAI returned invalid JSON') from None
        if (not isinstance(result, dict) or result.get('status') != 'completed'
                or not isinstance(result.get('output'), list)):
            raise OpenAIError('OpenAI response was incomplete or failed')
        if not all(isinstance(item, dict) for item in result['output']):
            raise OpenAIError('OpenAI response had invalid output items')
        return result

    def structured(self, messages, schema, timeout, name):
        response = self.create(messages, timeout, schema=schema, name=name)
        try:
            return json.loads(output_text(response))
        except (ValueError, UnicodeError):
            raise OpenAIError('Model returned invalid structured output') from None
