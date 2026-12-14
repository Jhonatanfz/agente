import os

from dotenv import load_dotenv

load_dotenv()


# Centralizo aquí la creación del modelo para pasar de Groq a Ollama tocando solo el .env
def crear_llm(temperature=None, max_tokens=None):
    proveedor = os.getenv("LLM_PROVIDER", "groq").strip().lower()
    temperature = temperature if temperature is not None else float(os.getenv("TEMPERATURE", "0.7"))
    max_tokens = max_tokens if max_tokens is not None else int(os.getenv("MAX_TOKENS", "2048"))

    if proveedor == "groq":
        api_key = os.getenv("GROQ_API_KEY", "").strip()
        if not api_key or "TU_CLAVE" in api_key:
            raise ValueError(
                "Falta configurar la variable de entorno GROQ_API_KEY para usar el proveedor Groq."
            )

        from langchain_groq import ChatGroq

        return ChatGroq(
            api_key=api_key,
            model=os.getenv("GROQ_MODEL", "openai/gpt-oss-120b").strip(),
            temperature=temperature,
            max_tokens=max_tokens,
        )

    from langchain_ollama import ChatOllama

    return ChatOllama(
        model=os.getenv("OLLAMA_MODEL", "llama3.2").strip(),
        base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").strip(),
        temperature=temperature,
    )
