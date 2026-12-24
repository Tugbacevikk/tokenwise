"""Is a model ready to answer? Checked before the first request, so the page can say what is
missing and how to fix it instead of failing after the user has written something."""

from __future__ import annotations

import os
from typing import Any

from ..config import CONFIG_FILE, Settings
from ..llm import ConfigError, LLMError, make_backend
from ..router import too_small
from .messages import turkish_error

LOCAL_MODEL = "qwen2.5-coder:7b"
CHECK_SECONDS = 4  # a status check must not hang like a real request may
KEYS = {"anthropic": "ANTHROPIC_API_KEY", "openrouter": "OPENROUTER_API_KEY"}


def _option(title: str, text: str, *commands: str) -> dict:
    return {"title": title, "text": text, "commands": list(commands)}


def _local_option(settings: Settings) -> dict:
    title = "Ücretsiz: kendi bilgisayarında çalışan model"
    pull = f"ollama pull {LOCAL_MODEL}"
    if (settings.root / CONFIG_FILE).exists():  # `init --local` keeps an existing file
        return _option(title, "Ollama'yı ollama.com adresinden kur, modeli indir. Sonra "
                       f'{CONFIG_FILE} içinde provider = "ollama" ve '
                       f'models = ["{LOCAL_MODEL}"] yaz.', pull)  # fmt: skip
    return _option(title, "Ollama'yı ollama.com adresinden kur, sonra bu komutları çalıştır.",
                   pull, f'python -m tokenwise init --local --root "{settings.root}"')  # fmt: skip


def _key_option(settings: Settings, key: str) -> dict:
    flag = " --openrouter" if settings.provider == "openrouter" else ""
    return _option("Ücretli: API anahtarı", f"Komut anahtarı terminalde sorar ve projedeki .env "
                   f"dosyasına {key} olarak yazar. Kullandıkça ödersin.",
                   f'python -m tokenwise init{flag} --root "{settings.root}"')  # fmt: skip


def check_setup(settings: Settings) -> dict:
    """{ready, provider, message, options}. Options are the ways out, simplest first. A message
    with ready=True is a warning: it works, but not well."""
    state = {"ready": True, "provider": settings.provider, "message": "", "options": []}

    def problem(message: str, *options: dict) -> dict:
        return {**state, "ready": False, "message": message, "options": list(options)}

    key = KEYS.get(settings.provider)
    if key:
        if os.getenv(key):
            return state  # the key itself is checked by the first request
        return problem("Cevap verecek bir yapay zekâ modeli henüz bağlı değil.",
                       _local_option(settings), _key_option(settings, key))  # fmt: skip
    try:
        backend: Any = make_backend(settings)
        backend.client.timeout = CHECK_SECONDS
        available = backend.list_models()
    except (ConfigError, LLMError) as exc:
        if settings.provider != "ollama":
            return problem(turkish_error(str(exc)) or "")
        return problem("Ollama'ya ulaşılamıyor. Büyük ihtimalle açık değil.",
                       _option("Ollama'yı başlat", "Ollama uygulamasını aç ya da bu komutu "
                               "çalıştır.", "ollama serve"))  # fmt: skip
    except Exception as exc:  # a timeout, or an answer that is not the expected JSON
        return problem(f"Model sunucusu beklenen cevabı vermedi: {exc}")
    missing = [m for m in settings.models if m not in available and f"{m}:latest" not in available]
    if not missing and all(too_small(m) for m in settings.models):
        change = _option("Daha büyük bir model kullan", f"Modeli indir, sonra {CONFIG_FILE} içinde "
                         f'models = ["{LOCAL_MODEL}"] yaz. Yaklaşık 5 GB bellek ister.',
                         *([f"ollama pull {LOCAL_MODEL}"] if settings.provider == "ollama" else
                           []))  # fmt: skip
        return {**state, "options": [change], "message": f"{', '.join(settings.models)} kod "
                "değiştirmek için küçük; önerilerinin çoğu yanlış çıkar."}  # fmt: skip
    if not missing:
        return state
    if settings.provider != "ollama":
        return problem(f"Model sunucusunda bulunamadı: {', '.join(missing)}. "
                       f"{CONFIG_FILE} içindeki models listesini düzelt.")  # fmt: skip
    return problem(f"Ollama açık ama şu model indirilmemiş: {', '.join(missing)}.",
                   _option("Modeli indir", "İndirme birkaç dakika sürebilir.",
                           *[f"ollama pull {m}" for m in missing]))  # fmt: skip
