"""Open the API console; never expose repository files over HTTP."""
import os
import webbrowser


def console_url():
    port = int(os.environ.get("AURA_SERVER_PORT", "8000"))
    return f"http://localhost:{port}/console"


if __name__ == "__main__":
    url = console_url()
    print(f"AURA console: {url} (start the Aura API first)")
    webbrowser.open(url)
