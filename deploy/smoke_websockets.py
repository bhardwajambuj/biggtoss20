"""Verify both local WebSocket upgrades without joining a game."""

import base64
import hashlib
import http.client
import secrets
import sys

_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def smoke(host="127.0.0.1", port=8020):
    for path, game in (("/ws", "hindi"), ("/marathi-ws", "marathi")):
        key = base64.b64encode(secrets.token_bytes(16)).decode("ascii")
        expected = base64.b64encode(hashlib.sha1((key + _WS_GUID).encode("ascii")).digest()).decode("ascii")
        conn = http.client.HTTPConnection(host, port, timeout=3)
        try:
            conn.request("GET", path, headers={"Connection": "Upgrade", "Upgrade": "websocket",
                                               "Sec-WebSocket-Key": key, "Sec-WebSocket-Version": "13"})
            with conn.getresponse() as response:
                connection = {token.strip().lower() for token in response.getheader("Connection", "").split(",")}
                if (response.status != 101
                        or "upgrade" not in connection
                        or response.getheader("Upgrade", "").lower() != "websocket"
                        or response.getheader("Sec-WebSocket-Accept") != expected
                        or response.getheader("X-Bigtoss-Game-Id") != game):
                    raise ValueError(f"{path}: expected WebSocket upgrade for {game}; got HTTP {response.status}"
                                     f" and game {response.getheader('X-Bigtoss-Game-Id')!r}")
        finally:
            conn.close()


if __name__ == "__main__":
    try:
        smoke()
    except (OSError, ValueError, http.client.HTTPException) as exc:
        print(f"WebSocket smoke failed: {exc}", file=sys.stderr)
        sys.exit(1)
