"""Reload documents into the running app. Pass the port if it is not 8000."""

import sys

import httpx

if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
    try:
        r = httpx.post(
            f"http://127.0.0.1:{port}/rag/reindex",
            json={},
            timeout=120,
            trust_env=False,
        )
        print(r.json())
        r.raise_for_status()
    except httpx.HTTPError as e:
        raise SystemExit("Check the running server and document folder. " + str(e))
