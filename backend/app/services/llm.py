from langchain_openai import ChatOpenAI
from app.core.config import settings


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
        )
    if provider == "gemini" and settings.gemini_api_key:
        return ChatOpenAI(
            api_key=settings.gemini_api_key,
            model=settings.gemini_model,
            base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
            temperature=0,
        )
    if provider == "groq" and settings.groq_api_key:
        return ChatOpenAI(
            api_key=settings.groq_api_key,
            model=settings.groq_model,
            base_url="https://api.groq.com/openai/v1",
            temperature=0,
        )
    return None
