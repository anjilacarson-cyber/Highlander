
from getpass import getpass
from google import genai
import keyring

SERVICE_NAME = "Highlander"
KEY_NAME = "gemini_api_key"
MODEL = "gemini-3.8-flash"


def main():
    print("\nHIGHLANDER GEMINI CONFIGURATION")
    print("--------------------------------")

    api_key = getpass("Enter your Gemini API key: ").strip()

    if not api_key:
        print("No API key entered.")
        return

    # Store the key securely so a temporary outage
    # does not force the user to enter it again.
    try:
        keyring.set_password(
            SERVICE_NAME,
            KEY_NAME,
            api_key
        )
        print("\nAPI key saved securely.")
    except Exception as error:
        print("\nCould not save API key:", error)
        return

    print("\nTesting Gemini connection...")

    try:
        with genai.Client(api_key=api_key) as client:
            response = client.models.generate_content(
                model=MODEL,
                contents="Reply with exactly: HIGHLANDER CONNECTED"
            )

        if not response.text:
            raise RuntimeError("Gemini returned an empty response.")

        print("\nSUCCESS!")
        print("Gemini connection verified.")
        print("Response:", response.text.strip())

    except Exception as error:
        print("\nGEMINI CONNECTION NOT AVAILABLE")
        print("Reason:", str(error))
        print("\nYour API key remains saved securely.")
        print("We can test the connection again later.")


if __name__ == "__main__":
    main()
