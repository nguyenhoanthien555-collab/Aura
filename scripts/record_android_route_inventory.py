"""Compare Android's declared HTTP routes with the FastAPI OpenAPI inventory."""

import json
import re
from collections import Counter

from core.paths import PROJECT_ROOT

REMOTE = PROJECT_ROOT / "android/app/src/main/java/com/aura/companion/data/remote"
METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE"}
BRIDGED_ANDROID_HTTP = {("GET", "/api/health"), ("POST", "/api/chat")}


def normalize(path):
    return re.sub(r"\{[^}]+\}", "{}", path)


def android_http_operations():
    source = (REMOTE / "AuraApi.kt").read_text(encoding="utf-8")
    return {
        (method, normalize("/" + path))
        for method, path in re.findall(r'@(GET|POST|PUT|PATCH|DELETE)\("([^"]+)"\)', source)
    }


def inventory():
    from server.main import app

    client = android_http_operations()
    upstream = {
        (method.upper(), normalize(path))
        for path, operations in app.openapi()["paths"].items()
        for method in operations
        if method.upper() in METHODS
    }
    stream = (REMOTE / "AuraStreamClient.kt").read_text(encoding="utf-8")
    bridge = (PROJECT_ROOT / "rust/yuna-transport/src/bridge.rs").read_text(encoding="utf-8")
    read_paths = bridge.split("const ANDROID_READ_PATHS:", 1)[1].split("];", 1)[0]
    reads = {("GET", path) for path in re.findall(r'"(/api/[^"]+)"', read_paths)}
    notification_block = bridge.split("if self.notification_slots.is_some()", 1)[1].split("}", 1)[0]
    notifications = {
        ((direct or filter_method).upper(), path)
        for path, direct, filter_method in re.findall(
            r'\.route\(\s*"(/api/notifications[^"]*)"\s*,\s*(?:(post)\(|on\(MethodFilter::(GET),)',
            notification_block,
        )
    }
    sync_paths = bridge.split("const ANDROID_SYNC_WRITES:", 1)[1].split("];", 1)[0]
    sync_paths += bridge.split("const ANDROID_SYNC_RESOLVE:", 1)[1].split(";", 1)[0]
    sync_writes = {("POST", normalize(path)) for path in re.findall(r'"(/api/[^"]+)"', sync_paths)}
    memory_writes = {("DELETE", "/api/memory/relations")}
    for name, method in (("POSTS", "POST"), ("DELETES", "DELETE")):
        paths = bridge.split(f"const ANDROID_MEMORY_{name}:", 1)[1].split("];", 1)[0]
        memory_writes.update((method, normalize(path)) for path in re.findall(r'"(/api/[^"]+)"', paths))
    settings_paths = bridge.split("const ANDROID_SETTINGS_WRITES:", 1)[1].split("];", 1)[0]
    settings_writes = {
        (method, path) for path, method in re.findall(r'"(/api/[^"]+)"\s*,\s*MethodFilter::(\w+)', settings_paths)
    }
    key_declaration = bridge.split("const ANDROID_PROVIDER_KEY:", 1)[1].split(";", 1)[0]
    key_path = normalize(re.search(r'"(/api/[^"]+)"', key_declaration)[1])
    settings_writes.update((method, key_path) for method in ("PUT", "DELETE"))
    device_paths = " ".join(bridge.split(f"const ANDROID_{group}_POSTS:", 1)[1].split("];", 1)[0]
                            for group in ("SCREEN", "DEVICE"))
    device_posts = {("POST", path) for path in re.findall(r'"(/api/[^"]+)"', device_paths)}
    opt_in = reads | notifications | sync_writes | memory_writes | settings_writes | device_posts
    return {
        "retrofit_methods": len(client),
        "fastapi_openapi_operations": len(upstream),
        "retrofit_operations_matched": len(client & upstream),
        "unmatched_client_operations": sorted(client - upstream),
        "remaining_retrofit_groups": dict(Counter(
            path.split("/")[2] for _, path in client - BRIDGED_ANDROID_HTTP
        )),
        "optional_bridged_reads_matched": len(client & upstream & reads),
        "optional_bridged_notifications_matched": len(client & upstream & notifications),
        "optional_bridged_sync_writes_matched": len(client & upstream & sync_writes),
        "optional_bridged_memory_writes_matched": len(client & upstream & memory_writes),
        "optional_bridged_settings_writes_matched": len(client & upstream & settings_writes),
        "optional_bridged_screen_and_device_matched": len(client & upstream & device_posts),
        "optional_bridge_operation_mismatches": sorted(opt_in - (client & upstream)),
        "remaining_with_optional_reads": len(client - BRIDGED_ANDROID_HTTP - reads),
        "remaining_with_all_bridge_options": len(client - BRIDGED_ANDROID_HTTP - opt_in),
        "ws_chat_declared": "/api/chat/stream" in stream,
    }


if __name__ == "__main__":
    print(json.dumps(inventory(), sort_keys=True))
