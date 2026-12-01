"""Per-request consent transport. A missing decision never grants consent."""
import json
import threading
import uuid


def request_tool_consent(tool, arguments, send_request, pending, *, timeout=30.0, force_review=False):
    request_id = str(uuid.uuid4())
    event = threading.Event()
    result = {"approved": False}
    pending[request_id] = (event, result)
    explicit = getattr(tool, "confirm_each_call", False) is True
    description = getattr(tool, "description", "")
    if explicit or force_review:
        # Exact draft, not an abbreviated description of permission to send.
        description += "\n" + json.dumps(arguments, ensure_ascii=False, indent=2)
    try:
        send_request({
            "type": "tool_consent_request", "request_id": request_id,
            "tool_name": tool.name, "tool_description": description,
            "requires_explicit_confirmation": explicit,
        })
        return event.wait(timeout=timeout) and result["approved"] is True
    except Exception:
        return False
    finally:
        pending.pop(request_id, None)
