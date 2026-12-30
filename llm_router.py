"""Routeur LLM : cloud (Gemini) ou local (Mistral 7B via Ollama)."""

import os
import time

from dotenv import load_dotenv
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_ollama import ChatOllama

load_dotenv()


def get_cloud_llm() -> ChatGoogleGenerativeAI:
    """Retourne le LLM cloud (Google AI Studio)."""
    return ChatGoogleGenerativeAI(
        model=os.environ["GEMINI_MODEL"],
        api_key=os.environ["GEMINI_API_KEY"],
        temperature=0.1,
    )


def get_local_llm() -> ChatOllama:
    """Retourne le LLM local (Ollama), pour les données confidentielles."""
    return ChatOllama(
        model=os.getenv("OLLAMA_MODEL", "mistral:7b-instruct"),
        base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434"),
        temperature=0.1,
        num_ctx=4096,
    )


if __name__ == "__main__":
    for nom, get_llm in [("Cloud", get_cloud_llm), ("Local", get_local_llm)]:
        debut = time.perf_counter()
        try:
            resultat = get_llm().invoke("Réponds uniquement OK").text
        except Exception as erreur:  # un LLM indisponible ne bloque pas l'autre test
            resultat = f"ERREUR : {type(erreur).__name__} - {erreur}"
        print(f"[{nom}] {resultat} ({time.perf_counter() - debut:.2f} s)")
