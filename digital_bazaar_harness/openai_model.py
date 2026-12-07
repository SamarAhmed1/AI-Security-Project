"""GPT agent adapter. All proposed actions still pass through the existing harness/MCP."""
import json
import os

if __package__:
    from .harness import Ollama
    from .openai_client import ResponsesAPI, OpenAIError, output_text, strict_schema
else:
    from harness import Ollama
    from openai_client import ResponsesAPI, OpenAIError, output_text, strict_schema


class OpenAIModel(Ollama):
    def __init__(self, model=None, client=None):
        self.client = client or ResponsesAPI(model)
        self.model = self.client.model

    def _strategy_json(self, schema, prompt, data, timeout):
        decision = self.client.structured([{'role':'system','content':prompt},
                                           {'role':'user','content':json.dumps(data)}],
                                          schema, timeout, 'negotiation_strategy')
        if not isinstance(decision, dict):
            raise OpenAIError('Invalid strategy object')
        return {key: value for key, value in decision.items() if value is not None}

    def chat(self, messages, tools, timeout):
        allowed = {tool['function']['name'] for tool in tools}
        functions = [{'type':'function','name':tool['function']['name'],
                      'description':tool['function']['description'], 'strict':True,
                      'parameters':strict_schema(tool['function']['parameters'])} for tool in tools]
        result = self.client.create(messages, timeout, tools=functions)
        calls = []
        for item in result['output']:
            if item.get('type') != 'function_call':
                continue
            if item.get('name') not in allowed:
                raise OpenAIError('Model proposed an unavailable tool')
            try:
                arguments = json.loads(item['arguments'])
            except (KeyError, TypeError, ValueError):
                raise OpenAIError('Invalid function arguments') from None
            if not isinstance(arguments, dict):
                raise OpenAIError('Function arguments must be an object')
            # Strict API schemas represent omitted optional arguments as null.
            arguments = {key: value for key, value in arguments.items() if value is not None}
            calls.append({'function': {'name':item['name'], 'arguments':arguments}})
        if len(calls) > 1:
            raise OpenAIError('Parallel tool calls are not permitted')
        if calls:
            return {'role':'assistant','content':'','tool_calls':calls}
        return {'role':'assistant','content':output_text(result)}


def model_from_env():
    provider = os.getenv('MODEL_PROVIDER', 'openai').strip().lower()
    if provider == 'openai':
        return OpenAIModel()
    if provider == 'ollama':
        return Ollama(os.environ['OLLAMA_MODEL'], os.getenv('OLLAMA_HOST', 'http://ollama:11434'))
    raise ValueError('MODEL_PROVIDER must be ollama or openai')
