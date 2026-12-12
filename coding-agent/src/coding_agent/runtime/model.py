from langchain_openrouter import ChatOpenRouter
from langchain_groq import ChatGroq
from langchain_nvidia_ai_endpoints import ChatNVIDIA
from openrouter import OpenRouter


def make_text_model(config, for_report=False, timeout_seconds=90, model_name=None):
    """Create the configured model without binding workspace tools."""
    if config.provider == "nvidia":
        options = {"max_tokens": 2500} if for_report else {}
        return ChatNVIDIA(model=model_name or config.model, api_key=config.api_key, temperature=0.4, top_p=0.95,
                          model_kwargs={"chat_template_kwargs": {"enable_thinking": not for_report}},
                          timeout=timeout_seconds, **options)
    if config.provider == "groq":
        return ChatGroq(model=config.model, api_key=config.api_key, timeout=30, max_retries=0)
    # Explicitly disable SDK retries so a rate limit is reported promptly.
    client = OpenRouter(api_key=config.api_key, timeout_ms=30000, retry_config=None)
    model = ChatOpenRouter(
        model=config.model,
        api_key=config.api_key,
        client=client,
        timeout=30000,
        max_retries=0,
        openrouter_provider={"require_parameters": True},
    )
    return model


def make_model(config, tools):
    # Each provider receives the same workspace tool descriptions.
    return make_text_model(config).bind_tools(tools)


def model_error(error):
    # Provider errors may contain secrets, so display only safe explanations.
    status = getattr(error, "status_code", None)
    if status == 429:
        return "Model provider rate limit reached. Please try again later."
    if status in (401, 403):
        return "Model provider rejected access. Check your API key and account."
    if status == 404:
        return "Model unavailable or does not support tool calling. Choose another free model."
    if isinstance(error, TimeoutError) or "timeout" in type(error).__name__.lower():
        return "The model request timed out. Please try again."
    return "The model request failed. Check your connection and model settings."
