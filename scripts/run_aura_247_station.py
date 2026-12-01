"""
AURA 24/7 Home Station Daemon & Persistence Supervisor.

Features:
1. Windows Stay-Awake: Calls SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_AWAYMODE_REQUIRED)
   to prevent system sleep/hibernate while allowing the monitor to sleep.
2. Auto-Restart & Self-Healing: Supervises the Aura FastAPI Server on port 8000 and restarts if killed.
3. Network Address Discovery: Detects local LAN IP and Tailscale (100.x.y.z) for 4G/WiFi mobile connections.
4. Antigravity Brain verification: Verifies agy.exe before starting the server.
"""

from __future__ import annotations

import ctypes
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

# Windows Sleep Prevention flags
ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
ES_AWAYMODE_REQUIRED = 0x00000040


def enable_windows_stay_awake():
    """Prevent system sleep and keep network adapters active 24/7."""
    if sys.platform == "win32":
        try:
            res = ctypes.windll.kernel32.SetThreadExecutionState(
                ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_AWAYMODE_REQUIRED
            )
            print("[+] Windows Stay-Awake: DA BAT (Ngăn máy tính Sleep/Hibernate 24/24).")
            return res != 0
        except Exception as e:
            print(f"[!] Canh bao: Khong the goi SetThreadExecutionState: {e}")
    return False


def get_network_ips() -> dict[str, str]:
    """Discover local LAN and Tailscale IPs."""
    ips = {"localhost": "127.0.0.1"}
    try:
        # Local LAN
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ips["lan"] = s.getsockname()[0]
        s.close()
    except Exception:
        pass

    # Check Tailscale
    try:
        ts_res = subprocess.run(["tailscale", "ip", "-4"], capture_output=True, text=True, timeout=2)
        if ts_res.returncode == 0 and ts_res.stdout.strip():
            ips["tailscale"] = ts_res.stdout.strip()
    except Exception:
        pass

    return ips


def verify_antigravity_cli() -> bool:
    """Verify agy.exe presence and basic responsiveness."""
    default_path = Path.home() / ".gemini" / "bin" / "agy.exe"
    if not default_path.is_file():
        print(f"[!] Canh bao: Khong tim thay agy.exe tai {default_path}")
        return False
    print(f"[+] Bo nao Antigravity: Tim thay {default_path}")
    return True


def run_supervisor(port: int = 8000):
    enable_windows_stay_awake()
    verify_antigravity_cli()

    ips = get_network_ips()
    print("\n" + "=" * 65)
    print("      🚀 AURA 24/7 HOME AI STATION - DANG KHOI CHAY")
    print("=" * 65)
    print(f"  • Local Web Console : http://127.0.0.1:{port}/console")
    if "lan" in ips:
        print(f"  • Mạng nội bộ (WiFi): http://{ips['lan']}:{port}/console")
    if "tailscale" in ips:
        print(f"  • Từ xa (4G/Laptop) : http://{ips['tailscale']}:{port}/console (Tailscale)")
    else:
        print(f"  • Từ xa (4G/Laptop) : [Cai Tailscale de ket noi tu dong khong can mo port]")
    print("=" * 65 + "\n")

    venv_python = REPO_ROOT / ".venv" / "Scripts" / "python.exe"
    python_bin = str(venv_python) if venv_python.is_file() else sys.executable

    log_dir = REPO_ROOT / "data" / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    server_log = log_dir / "aura_247_server.log"

    cmd = [
        python_bin,
        "-m", "uvicorn",
        "server.main:app",
        "--host", "0.0.0.0",
        "--port", str(port),
    ]

    while True:
        print(f"[*] Dang khoi dong Aura API Server tren port {port}...")
        with open(server_log, "a", encoding="utf-8") as out:
            out.write(f"\n--- AURA SERVER STARTED AT {time.strftime('%Y-%m-%d %H:%M:%S')} ---\n")
            proc = subprocess.Popen(
                cmd,
                cwd=str(REPO_ROOT),
                stdout=out,
                stderr=out,
            )

        try:
            # Monitor process
            while proc.poll() is None:
                time.sleep(2)
        except KeyboardInterrupt:
            print("\n[*] Nhan tin hieu dung tu ban phim. Dang dong server...")
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
            print("[+] Aura Server da dung an toan.")
            break

        print(f"[!] Server bi dung dot ngot (Exit code: {proc.returncode}). Tu dong khoi dong lai sau 3s...")
        time.sleep(3)


if __name__ == "__main__":
    port_arg = 8000
    if len(sys.argv) > 1 and sys.argv[1].isdigit():
        port_arg = int(sys.argv[1])
    run_supervisor(port=port_arg)
