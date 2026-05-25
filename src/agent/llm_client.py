from litellm import acompletion, token_counter

from src.agent.tools import TOOLS_SCHEMA
from src.config.key_router import KeyRouter
from src.config.models import TaskCategory

class LLMClient:
    def __init__(self):
        self.router = KeyRouter()

    async def stream_chat(self, messages: list[dict], task_category: TaskCategory = TaskCategory.PLANNING):
        try:
            estimated_tokens = token_counter(model="gpt-3.5-turbo", messages=messages)
        except Exception:
            estimated_tokens = 1000

        key, model_name = self.router.get_best_key_and_model(
            task_category, estimated_tokens=estimated_tokens
        )

        # --- МАГИЯ ОБХОДА БЛОКИРОВОК ИНСТРУМЕНТОВ ---
        request_model = model_name
        api_base = None

        # Для OpenRouter мы маскируемся под провайдера OpenAI.
        # Это отключает проверки LiteLLM, и он пропускает любые модели с инструментами.
        if key.provider == "openrouter":
            pure_model = model_name.replace("openrouter/", "")
            request_model = f"openai/{pure_model}"
            api_base = "https://openrouter.ai/api/v1"

        try:
            response = await acompletion(
                model=request_model,
                api_base=api_base, # Передаем URL OpenRouter (если это он)
                messages=messages,
                api_key=key.actual_key,
                stream=True,
                tools=TOOLS_SCHEMA,
                tool_choice="auto",
            )

            tool_calls_buffer = []

            async for chunk in response:
                delta = chunk.choices[0].delta

                reasoning = getattr(delta, "reasoning_content", None)
                if reasoning:
                    yield {"type": "thought", "data": reasoning}

                if delta.content:
                    yield {"type": "content", "data": delta.content}

                if getattr(delta, "tool_calls", None):
                    for tc_chunk in delta.tool_calls:
                        idx = tc_chunk.index
                        while len(tool_calls_buffer) <= idx:
                            tool_calls_buffer.append(
                                {
                                    "id": "",
                                    "type": "function",
                                    "function": {"name": "", "arguments": ""},
                                }
                            )

                        if tc_chunk.id:
                            tool_calls_buffer[idx]["id"] += tc_chunk.id
                        if getattr(tc_chunk.function, "name", None):
                            tool_calls_buffer[idx]["function"]["name"] += tc_chunk.function.name
                        if getattr(tc_chunk.function, "arguments", None):
                            tool_calls_buffer[idx]["function"]["arguments"] += tc_chunk.function.arguments

            if tool_calls_buffer:
                yield {"type": "tool_calls", "data": tool_calls_buffer}

            self.router.track_usage(key.id, model_name, estimated_tokens)

        except Exception as e:
            yield {"type": "error", "data": f"\n\n⚠️ **Ошибка API ({model_name}):** {str(e)}"}