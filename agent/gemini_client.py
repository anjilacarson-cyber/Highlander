import random
import time

import keyring
from google import genai
from PySide6.QtCore import QSettings

SERVICE_NAME = "Highlander"
KEY_NAME = "gemini_api_key"
DEFAULT_MODEL = "gemini-3.8-flash"


def save_api_key(api_key):
    api_key = str(api_key or "").strip()
    if not api_key:
        raise ValueError("API key cannot be empty.")
    keyring.set_password(SERVICE_NAME, KEY_NAME, api_key)


def get_api_key():
    return keyring.get_password(SERVICE_NAME, KEY_NAME)


def get_model():
    settings = QSettings("Highlander", "Highlander")
    return str(settings.value("gemini_model", DEFAULT_MODEL))


def save_model(model):
    model = str(model or "").strip()
    if not model:
        raise ValueError("Choose or enter a Gemini model name.")
    QSettings("Highlander", "Highlander").setValue("gemini_model", model)


def list_available_models(api_key=None):
    """Return models visible to this API key that advertise generateContent."""
    api_key = api_key or get_api_key()
    if not api_key:
        raise ValueError("Enter a Gemini API key before refreshing models.")

    names = []
    with genai.Client(api_key=api_key) as client:
        for item in client.models.list():
            name = str(getattr(item, "name", "") or "").strip()
            actions = getattr(item, "supported_actions", None)
            if not name:
                continue
            if actions and not any(str(action).lower() == "generatecontent" for action in actions):
                continue
            if name.startswith("models/"):
                name = name.split("/", 1)[1]
            if name.startswith("gemini-"):
                names.append(name)

    # Put general-purpose models first when they are available to this key.
    preferred = ["gemini-3.8-flash", "gemini-4-hydrogen", "gemini-4-neon",
                 "gemini-4-carbon", "gemini-3.5-flash-lite"]
    unique = set(names)
    ordered = [name for name in preferred if name in unique]
    ordered.extend(sorted(unique - set(ordered)))
    return ordered


def _retryable(error):
    message = str(error).lower()
    markers = (
        "503", "505", "service unavailable", "unavailable", "overloaded",
        "high demand", "429", "resource_exhausted", "rate limit",
        "500", "502", "504", "408", "timeout", "temporarily"
    )
    return any(marker in message for marker in markers)


def generate_response(prompt, api_key=None, model=None, max_attempts=4):
    api_key = api_key or get_api_key()
    model = str(model or get_model()).strip()
    if not api_key:
        raise ValueError("No Gemini API key has been configured.")
    if not model:
        raise ValueError("No Gemini model has been selected.")

    last_error = None
    for attempt in range(max(1, int(max_attempts))):
        try:
            with genai.Client(api_key=api_key) as client:
                response = client.models.generate_content(
                    model=model,
                    contents=prompt,
                )
            text = getattr(response, "text", None)
            if not text or not str(text).strip():
                raise RuntimeError("Gemini returned an empty response.")
            return str(text).strip()
        except Exception as exc:
            last_error = exc
            if attempt >= max_attempts - 1 or not _retryable(exc):
                break
            delay = min(20, 2 ** attempt) + random.uniform(0.2, 0.9)
            time.sleep(delay)

    message = str(last_error or "Unknown Gemini error")
    lower = message.lower()
    if "503" in lower or "505" in lower or "overloaded" in lower or "high demand" in lower or "unavailable" in lower:
        raise RuntimeError(
            f"Gemini model '{model}' is temporarily overloaded. Highlander retried the request with backoff. "
            "Try another model from Refresh Models, or retry later. Original error: " + message
        ) from last_error
    if "429" in lower or "resource_exhausted" in lower or "rate limit" in lower:
        raise RuntimeError(
            f"Gemini rate limit or quota was reached for '{model}'. Highlander retried the request. "
            "Check the API project's quota and try again later. Original error: " + message
        ) from last_error
    raise RuntimeError(f"Gemini request failed for model '{model}': {message}") from last_error


def test_connection(api_key=None, model=None):
    return generate_response(
        "Reply with exactly: HIGHLANDER CONNECTED",
        api_key=api_key,
        model=model,
    )
