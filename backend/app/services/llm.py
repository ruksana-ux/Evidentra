import asyncio
import inspect
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from langchain_openai import ChatOpenAI
from app.core.config import settings

# Hard ceiling for every LLM API call (Gemini, OpenAI, Groq). This keeps
# background research jobs responsive even when a provider stalls or returns
# repeated free-tier 429 responses.
LLM_TIMEOUT_SECONDS = 25.0

# Strict ceiling for post-approval graph nodes (verifier adjudication and the
# SHA-256 synthesizer). A stalled Gemini/OpenAI/Groq call must never block the
# final report stage past this bound.
NODE_LLM_TIMEOUT_SECONDS = 15.0


def node_llm_timeout() -> float:
    """Return the strict 15s post-approval LLM timeout (respecting lower overrides)."""
    return min(NODE_LLM_TIMEOUT_SECONDS, LLM_TIMEOUT_SECONDS)


def get_chat_model():
    """Return a configured chat model for openai, gemini, or groq, or None in demo mode."""
    provider = (settings.llm_provider or "demo").lower()
    if provider == "demo":
        return None
    if provider == "openai" and settings.openai_api_key:
        return ChatOpenAI(
            api_key=settings.openai_api_key,
            model=settings.openai_model,
            temperature=0,
            timeout=LLM_TIMEOUT_SECONDS,
            max_retries=0,
        )
    if provider == "gemini" and settings.gemini_api_key:
        return ChatOpenAI(
            api_key=settings.gemini_api_key,
            model=settings.gemini_model,
            base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
            temperature=0,
            timeout=LLM_TIMEOUT_SECONDS,
            max_retries=0,
        )
    if provider == "groq" and settings.groq_api_key:
        return ChatOpenAI(
            api_key=settings.groq_api_key,
            model=settings.groq_model,
            base_url="https://api.groq.com/openai/v1",
            temperature=0,
            timeout=LLM_TIMEOUT_SECONDS,
            max_retries=0,
        )
    return None


def _settle_result(future: asyncio.Future, value: Any) -> None:
    if not future.done():
        future.set_result(value)


def _settle_exception(future: asyncio.Future, exc: BaseException) -> None:
    if not future.done():
        future.set_exception(exc)


async def ainvoke_with_timeout(
    model: Any,
    prompt: str,
    timeout: float | None = None,
) -> Any:
    """Invoke a chat model with a strict ``asyncio.wait_for`` timeout."""
    effective_timeout = LLM_TIMEOUT_SECONDS if timeout is None else timeout

    async def _invoke() -> Any:
        ainvoke = getattr(model, "ainvoke", None)
        if callable(ainvoke):
            result = ainvoke(prompt)
            if inspect.isawaitable(result):
                return await result
            return result

        # Minimal sync-only model fakes (and providers without an async
        # client) run in a daemon thread so a hung call cannot block loop
        # shutdown after asyncio.wait_for cancels the wait.
        loop = asyncio.get_running_loop()
        future: asyncio.Future = loop.create_future()

        def _run_sync() -> None:
            try:
                value = model.invoke(prompt)
            except BaseException as exc:  # pragma: no cover - surfaced to caller
                if not loop.is_closed():
                    loop.call_soon_threadsafe(_settle_exception, future, exc)
            else:
                if not loop.is_closed():
                    loop.call_soon_threadsafe(_settle_result, future, value)

        threading.Thread(
            target=_run_sync,
            daemon=True,
            name="evidentra-llm-call",
        ).start()
        return await future

    return await asyncio.wait_for(_invoke(), timeout=effective_timeout)


def invoke_with_timeout(
    model: Any,
    prompt: str,
    timeout: float | None = None,
) -> Any:
    """Synchronous bridge for sync graph/verifier code with the same 25s hard timeout."""
    effective_timeout = LLM_TIMEOUT_SECONDS if timeout is None else timeout
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(ainvoke_with_timeout(model, prompt, timeout=effective_timeout))

    # A loop is already running in this thread; isolate asyncio.run in a worker
    # so the caller's loop stays alive and the wait_for timeout is enforced.
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="evidentra-llm") as pool:
        future = pool.submit(
            asyncio.run,
            ainvoke_with_timeout(model, prompt, timeout=effective_timeout),
        )
        return future.result(timeout=effective_timeout + 1.0)


def extract_llm_text(response: Any) -> str:
    """Normalize LangChain/OpenAI/Gemini/Groq response content to plain text."""
    raw = getattr(response, "content", response)
    if isinstance(raw, list):
        raw = "".join(
            str(part.get("text", part)) if isinstance(part, dict) else str(part)
            for part in raw
        )
    return str(raw).strip()
