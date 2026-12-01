# Phase 19: LAN discovery foundation

Implemented against `AURA_ULTIMATE_MASTER_PLAN_2026.md` supplied from D:\AURA\docs
on 2026-11-02. Its phase numbering is separate from the older JARVIS checklist.

Core advertises `_aura-core._tcp.local.` using DNS-SD, with its listening port,
LAN IPv4, protocol version, HTTP scheme, and requirement for bearer authentication.
No credentials, user identity, device identifiers, or personal data enter TXT records.
Discovery starts and closes with the FastAPI lifespan. Multicast failures or an
absent optional dependency leave the normal manually configured API available.
While enabled, a background monitor checks the address every 30 seconds. It
retains healthy sockets, withdraws a service when no LAN address resolves, and
re-registers after DHCP changes or a failed initial registration. Closing the
application cancels the monitor before closing its multicast sockets. A fixed
address override remains fixed; clear it to follow hostname-resolved DHCP changes.

Android's Connection hub and legacy Settings screen have **Find Aura on Wi-Fi**.
Scanning lasts up to 12 seconds and is cancelled when the screen leaves the
foreground. Services are resolved sequentially for older Android implementations;
lost services are removed and late callbacks after cancellation are ignored.
Only compatible RFC1918 IPv4 results appear. A selected result fills the URL draft
and clears the token draft. It does not save, connect, or send an existing token.
Enter the token for that Core, then use Test/Save as usual. DNS-SD is discovery,
not authenticated pairing, so automatic credential-bearing roaming is deferred.

The shared Android client now refuses requests outside the saved scheme, host,
port and base path, including requests queued before switching or disconnecting.
Redirects cannot forward private request bodies to another endpoint. Native
WebSocket authentication uses the bearer header, keeping tokens out of URLs;
browser query-token authentication remains compatible. Deploy the new Core first
when upgrading an installed mobile client.

## Enable on a Windows Core

From the checkout with its usual Python environment:

```powershell
python -m pip install -r requirements-lan.txt
$env:AURA_SERVER_HOST = '0.0.0.0'
$env:AURA_SERVER_DISCOVERY_ENABLED = 'true'
$env:AURA_SERVER_DISCOVERY_ADDRESS = '192.168.1.10' # this PC's actual Wi-Fi IPv4
# Set AURA_SERVER_AUTH_TOKEN through your existing private configuration.
python -m server.main
```

The address override is recommended on hosts with virtual adapters or multiple
NICs. Without it, Core selects an RFC1918 address resolved from the hostname.
A specific bind address must match the advertisement; a loopback-only listener
cannot be advertised. Discovery refuses to publish when no bearer token is set.
The port is taken from existing server settings, including the `PORT` override.

Use the debug APK for local HTTP. Release network security remains HTTPS-only;
this implementation does not advertise a TLS proxy. Keep manually configured
HTTPS/Tailscale endpoints for remote access. The feature does not configure VPN,
firewall, router multicast, or Android background heartbeat permissions.

On the same trusted Wi-Fi, permit the Core's TCP port and UDP 5353 on Windows'
private network profile if needed. Guest network isolation can prevent discovery.
Then open Android Settings → Connection → Find Aura on Wi-Fi. No `adb reverse`
is needed for the resulting LAN URL.

## Verification (2026-11-02)

Latest follow-up: 115 targeted backend tests passed (server, LAN lifecycle,
security hardening); Android 397 tests passed with zero failures/errors. Debug
APK rebuilt. The tests exercise DHCP changes, loss/recovery of the LAN address,
background retries and monitor cancellation, stale requests after switching or
disconnecting, redirected POST/WebSocket handshakes, token header removal, and
native-header/browser-query WebSocket compatibility. Four boundary tests were
first run against the previous client and all failed, reproducing the defects.
No physical Wi-Fi/device deployment was performed in this follow-up.

Initial foundation verification:

- Targeted backend: 80 passed, 1 skipped (discovery, server, deploy startup).
- Android: 391 tests, zero failures/errors; `assembleDebug` succeeded.
- Pinned zeroconf 0.153.0: real registration and socket cleanup passed on loopback,
  installed in an isolated temporary dependency directory.
- Wider backend run excluding the environment-dependent auth test file:
  3229 passed, 4 skipped, 1 deselected, 2 failures in unchanged Windows PC tools
  (`test_the_real_reading_does_not_name_the_owner_or_their_machine` and
  `test_the_real_process_source_reads_this_machine`).
- The separate auth test run had 72 passed, 1 skipped, 1 failure because
  `test_server_project_env_is_not_cwd_dependent` requires this worktree's absent
  private `.env`. No real credentials were copied into this checkout.
- PC–Android discovery on a physical Wi-Fi network has not been verified.

## Remaining roadmap

Phase 19 still needs authenticated host identity/pairing before automatic roaming,
background reconnect/heartbeat, configured VPN fallback, and durable offline sync.
Phase 20's dynamic briefing and duplex call mode are separate pending work.
The supplied comprehensive report describes capabilities that this older checkout
does not contain; do not assume its feature completion matrix applies here.

API references: [Android NSD](https://developer.android.com/reference/android/net/nsd/NsdManager),
[python-zeroconf](https://python-zeroconf.readthedocs.io/en/latest/api.html).
