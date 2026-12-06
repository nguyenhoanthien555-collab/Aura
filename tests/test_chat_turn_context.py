from fastapi.testclient import TestClient

from scripts.record_rust_chat_contract import MESSAGE, SESSION, TOKEN, fixture_app


def test_chat_transports_return_the_same_client_turn_identifiers():
    turn = {
        "request_id": "turn-1",
        "conversation_id": "conversation-1",
        "client_msg_id": "message-1",
    }
    headers = {"Authorization": f"Bearer {TOKEN}"}
    with fixture_app() as app, TestClient(app) as client:
        result = client.post(
            "/api/chat",
            json={"message": MESSAGE, "session_id": SESSION, "context": turn},
            headers=headers,
        )
        assert result.status_code == 200
        assert result.json()["request_id"] == turn["request_id"]
        assert result.json()["conversation_id"] == turn["conversation_id"]

        with client.websocket_connect(f"/api/chat/stream?session_id={SESSION}", headers=headers) as stream:
            stream.send_json({"message": MESSAGE, "context": turn})
            started, _, _, complete = [stream.receive_json() for _ in range(4)]
        assert (started["type"], complete["type"]) == ("started", "complete")
        for frame in (started, complete):
            assert {key: frame[key] for key in turn} == turn
