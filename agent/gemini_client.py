
from google import genai
import keyring

from PySide6.QtCore import QSettings

SERVICE_NAME = "Highlander"
KEY_NAME = "gemini_api_key"
DEFAULT_MODEL = "gemini-3.5-flash-lite"


def save_api_key(api_key):
    api_key = api_key.strip()

    if not api_key:
        raise ValueError("API key cannot be empty.")

    keyring.set_password(
        SERVICE_NAME,
        KEY_NAME,
        api_key
    )


def get_api_key():
    return keyring.get_password(
        SERVICE_NAME,
        KEY_NAME
    )


def get_model():
    settings = QSettings(
        "Highlander",
        "Highlander"
    )

    return settings.value(
        "gemini_model",
        DEFAULT_MODEL
    )


def generate_response(prompt):
    api_key = get_api_key()

    if not api_key:
        raise ValueError(
            "No Gemini API key has been configured."
        )

    model = get_model()

    with genai.Client(api_key=api_key) as client:
        response = client.models.generate_content(
            model=model,
            contents=prompt
        )

    if not response.text:
        raise RuntimeError(
            "Gemini returned an empty response."
        )

    return response.text.strip()


def test_connection():
    return generate_response(
        "Reply with exactly: HIGHLANDER CONNECTED"
    )
