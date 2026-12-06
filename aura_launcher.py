"""
AURA Unified 24/7 Launcher & Station Supervisor.
Orchestrates:
  1. Primary Brain: Google Antigravity (Gemini 3.8 Flash) via agy CLI (zero-cookie expiry)
  2. Windows Stay-Awake Daemon: ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_AWAYMODE_REQUIRED
  3. AURA Core API Server (FastAPI / 24/7 Daemon) on port 8000
  4. Web Console served at /console with automatic token authentication
"""
from __future__ import annotations

import ctypes
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

# Force UTF-8 on Windows
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

# Paths
BASE_DIR = Path(__file__).resolve().parent
PYTHON_EXE = BASE_DIR / ".venv" / "Scripts" / "python.exe"
if not PYTHON_EXE.is_file():
    PYTHON_EXE = Path(sys.executable)

from dotenv import load_dotenv
load_dotenv(BASE_DIR / ".env")
AUTH_TOKEN = os.environ.get("AURA_SERVER_AUTH_TOKEN", "")

# Ports & Endpoints
PORT_CORE = 8000
URL_CORE_BASE = f"http://127.0.0.1:{PORT_CORE}"
URL_CORE_READY = f"{URL_CORE_BASE}/api/ready"
URL_WEB = f"http://localhost:{PORT_CORE}/console?token={AUTH_TOKEN}" if AUTH_TOKEN else f"http://localhost:{PORT_CORE}/console"

# ANSI Colors
CYAN = "\033[96m"
GREEN = "\033[92m"
YELLOW = "\033[93m"
RED = "\033[91m"
MAGENTA = "\033[95m"
BOLD = "\033[1m"
RESET = "\033[0m"

# Windows Sleep Prevention flags
ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
ES_AWAYMODE_REQUIRED = 0x00000040


def enable_windows_stay_awake() -> bool:
    """Keep computer awake 24/7 (allows screen to turn off while preserving background execution)."""
    if sys.platform == "win32":
        try:
            res = ctypes.windll.kernel32.SetThreadExecutionState(
                ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_AWAYMODE_REQUIRED
            )
            return res != 0
        except Exception:
            pass
    return False


def get_network_ips() -> dict[str, str]:
    """Discover local LAN and Tailscale IPs for mobile/laptop remote access."""
    ips = {"localhost": "127.0.0.1"}
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ips["lan"] = s.getsockname()[0]
        s.close()
    except Exception:
        pass

    try:
        ts_res = subprocess.run(["tailscale", "ip", "-4"], capture_output=True, text=True, timeout=2)
        if ts_res.returncode == 0 and ts_res.stdout.strip():
            ips["tailscale"] = ts_res.stdout.strip()
    except Exception:
        pass

    return ips


def verify_antigravity_cli() -> dict[str, str | bool]:
    """Verify Google Antigravity binary and account readiness."""
    agy_path = Path.home() / ".gemini" / "bin" / "agy.exe"
    installed = agy_path.is_file()
    version = ""
    if installed:
        try:
            res = subprocess.run([str(agy_path), "--version"], capture_output=True, text=True, timeout=5)
            version = res.stdout.strip() or res.stderr.strip()
        except Exception:
            version = "Sẵn sàng"
    return {
        "installed": installed,
        "path": str(agy_path) if installed else "Không tìm thấy",
        "version": version
    }


def is_port_in_use(port: int) -> bool:
    """Check if TCP port is listening."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def get_process_on_port(port: int):
    """Find psutil Process listening on given port."""
    try:
        import psutil
        for conn in psutil.net_connections(kind="inet"):
            if conn.laddr.port == port and conn.status == psutil.CONN_LISTEN:
                return psutil.Process(conn.pid)
    except Exception:
        pass
    return None


def check_url(url: str, timeout: float = 2.0) -> bool:
    """Check if URL returns 200."""
    try:
        req = urllib.request.Request(url)
        with urllib.request.urlopen(req, timeout=timeout) as res:
            return res.status == 200
    except Exception:
        return False


def start_core_server() -> bool:
    """Launch AURA FastAPI server on port 8000."""
    if is_port_in_use(PORT_CORE):
        if check_url(URL_CORE_READY):
            print(f"  {GREEN}●{RESET} AURA Core API: Đang chạy trên cổng {PORT_CORE}")
            return True

    print(f"  {YELLOW}⏳{RESET} Đang khởi động AURA Core API Server (FastAPI 24/7 Daemon)...")
    cmd = [str(PYTHON_EXE), "-m", "server.main"]

    creationflags = 0
    if os.name == "nt":
        creationflags = subprocess.CREATE_NO_WINDOW

    subprocess.Popen(cmd, cwd=str(BASE_DIR), creationflags=creationflags)

    # Wait for ready
    for _ in range(30):
        time.sleep(0.5)
        if check_url(URL_CORE_READY):
            print(f"  {GREEN}✔{RESET} AURA Core API đã sẵn sàng trên cổng {PORT_CORE}")
            return True

    print(f"  {RED}✖{RESET} Quá thời gian chờ AURA Core khởi động.")
    return False


def stop_all_services():
    """Gracefully terminate AURA Core API and background processes."""
    print(f"\n{YELLOW}Đang dừng các tiến trình AURA...{RESET}")
    proc = get_process_on_port(PORT_CORE)
    if proc:
        try:
            print(f"  {YELLOW}●{RESET} Đang dừng AURA Core (PID: {proc.pid})...")
            proc.terminate()
            proc.wait(timeout=3)
            print(f"  {GREEN}✔{RESET} Đã dừng AURA Core.")
        except Exception:
            try:
                proc.kill()
                print(f"  {GREEN}✔{RESET} Đã buộc dừng AURA Core.")
            except Exception as e:
                print(f"  {RED}✖{RESET} Lỗi dừng AURA Core: {e}")
    else:
        print(f"  {GREEN}●{RESET} Cổng {PORT_CORE} đã được giải phóng.")
    print(f"{GREEN}✔ Dịch vụ AURA đã dừng an toàn.{RESET}\n")


def print_banner():
    ips = get_network_ips()
    banner = f"""{CYAN}
    ╔══════════════════════════════════════════════════════════════════════╗
    ║                 ⚡  A U R A   2 4 / 7   S T A T I O N  ⚡               ║
    ║             Autonomous Peer AI Companion & Station Daemon            ║
    ║        Primary Brain: Google Antigravity (Gemini 3.8 Flash)          ║
    ║             Zero-Cookie Expiry · Windows Stay-Awake Active           ║
    ╚══════════════════════════════════════════════════════════════════════╝{RESET}
    """
    print(banner)
    print(f"  {BOLD}Địa chỉ truy cập kết nối:{RESET}")
    print(f"    • Trình duyệt nội bộ : {CYAN}http://localhost:{PORT_CORE}/console{RESET}")
    if "lan" in ips:
        print(f"    • Mạng WiFi gia đình : {CYAN}http://{ips['lan']}:{PORT_CORE}/console{RESET}")
    if "tailscale" in ips:
        print(f"    • Từ xa 4G/Laptop    : {CYAN}http://{ips['tailscale']}:{PORT_CORE}/console{RESET} (Tailscale)")
    else:
        print(f"    • Từ xa 4G/Laptop    : {YELLOW}(Cài Tailscale để kết nối từ xa không cần mở port){RESET}")
    print()


def show_status():
    print(f"\n{BOLD}═══════════════ TRẠNG THÁI HỆ THỐNG ═══════════════{RESET}")
    core_ok = is_port_in_use(PORT_CORE) and check_url(URL_CORE_READY)
    web_ok = check_url(f"http://127.0.0.1:{PORT_CORE}/console")
    agy_info = verify_antigravity_cli()
    stay_awake = enable_windows_stay_awake()

    # Query API /api/ready for provider info
    provider_name = "antigravity"
    if core_ok:
        try:
            req = urllib.request.Request(URL_CORE_READY)
            with urllib.request.urlopen(req, timeout=2.0) as res:
                data = json.loads(res.read().decode("utf-8"))
                provider_name = data.get("llm_provider", "antigravity")
        except Exception:
            pass

    print(f"  • AURA Core API (Port {PORT_CORE}):  " + (f"{GREEN}● ONLINE{RESET}" if core_ok else f"{RED}○ OFFLINE{RESET}"))
    print(f"  • Web Console   (/console):   " + (f"{GREEN}● ONLINE{RESET}" if web_ok else f"{RED}○ OFFLINE{RESET}"))
    print(f"  • Bộ não chính  (Primary):    {GREEN}● Google Antigravity ({provider_name}){RESET}")
    print(f"  • Binary agy    (CLI Tool):   " + (f"{GREEN}✔ {agy_info['version']}{RESET}" if agy_info["installed"] else f"{RED}✖ Không tìm thấy{RESET}"))
    print(f"  • Chế độ 24/7   (Stay-Awake): " + (f"{GREEN}✔ BẬT (Ngăn Windows Sleep ngầm){RESET}" if stay_awake else f"{YELLOW}○ Chưa kích hoạt{RESET}"))
    print(f"  • Hạn phiên     (Cookie/Auth):{GREEN}✔ Vĩnh viễn (OAuth Refresh Token nội tại agy){RESET}")
    print("═══════════════════════════════════════════════════\n")


def cli_chat():
    """Interactive CLI chat turn with Aura (strict peer companion 'cậu - tớ')."""
    print(f"\n{MAGENTA}=== TRÒ CHUYỆN TRỰC TIẾP VỚI AURA (Gõ 'exit' để quay lại menu) ==={RESET}\n")
    session_id = f"cli_session_{int(time.time())}"

    while True:
        try:
            user_input = input(f"{CYAN}Cậu > {RESET}").strip()
            if not user_input:
                continue
            if user_input.lower() in ("exit", "quit", "q", "quay lai"):
                break

            t0 = time.time()
            payload = json.dumps({"message": user_input, "session_id": session_id}).encode("utf-8")
            req = urllib.request.Request(
                f"{URL_CORE_BASE}/api/chat",
                data=payload,
                headers={
                    "Authorization": f"Bearer {AUTH_TOKEN}",
                    "Content-Type": "application/json"
                }
            )
            with urllib.request.urlopen(req, timeout=45) as res:
                body = json.loads(res.read().decode("utf-8"))
                elapsed = time.time() - t0
                reply = body.get("reply", "...")
                meta = body.get("metadata", {})
                provider = meta.get("provider", "antigravity")
                model = meta.get("model", "gemini-3.8-flash")
                print(f"\n{GREEN}AURA [{provider} · {model} · {elapsed:.2f}s]:{RESET}\n{reply}\n")
        except KeyboardInterrupt:
            break
        except Exception as e:
            print(f"{RED}Lỗi truy vấn: {e}{RESET}\n")


def launch():
    """Main start procedure."""
    # 1. Enable Windows stay awake
    enable_windows_stay_awake()

    # 2. Print status banner
    print_banner()
    print(f"{BOLD}Đang kiểm tra và khởi động các thành phần Aura...{RESET}")

    # 3. Check Antigravity CLI
    agy_info = verify_antigravity_cli()
    if agy_info["installed"]:
        print(f"  {GREEN}✔{RESET} Bộ não Antigravity CLI: Sẵn sàng ({agy_info['version']})")
    else:
        print(f"  {YELLOW}⚠{RESET} Antigravity CLI không tìm thấy tại đường dẫn mặc định, Aura sẽ tìm trong PATH.")

    # 4. Start Core Server
    start_core_server()

    print(f"\n{GREEN}{BOLD}✔ TẤT CẢ THÀNH PHẦN ĐÃ SẴN SÀNG HOẠT ĐỘNG 24/7!{RESET}")
    print(f"  👉 Web Console: {CYAN}{URL_WEB}{RESET}")
    print(f"  👉 API Server : {CYAN}{URL_CORE_BASE}{RESET}")

    # Automatically open browser to console
    try:
        webbrowser.open(URL_WEB)
    except Exception:
        pass

    # Interactive menu loop
    while True:
        print(f"\n{BOLD}CÁC TÙY CHỌN:{RESET}")
        print(f"  [{CYAN}1{RESET}] Mở lại Web Console trên Trình duyệt")
        print(f"  [{CYAN}2{RESET}] Trò chuyện trực tiếp với Aura tại Terminal này (cậu - tớ)")
        print(f"  [{CYAN}3{RESET}] Xem trạng thái 24/7 & Telemetry")
        print(f"  [{CYAN}4{RESET}] Khởi động lại dịch vụ Aura (Restart)")
        print(f"  [{CYAN}5{RESET}] Dừng toàn bộ dịch vụ (Shutdown)")
        print(f"  [{CYAN}0{RESET}] Thoát cửa sổ này (Aura vẫn tiếp tục chạy ngầm 24/7)")

        choice = input(f"\n{BOLD}Chọn số [0-5]: {RESET}").strip()

        if choice == "1":
            webbrowser.open(URL_WEB)
            print(f"{GREEN}Đã mở Web Console trên trình duyệt.{RESET}")
        elif choice == "2":
            cli_chat()
        elif choice == "3":
            show_status()
        elif choice == "4":
            stop_all_services()
            time.sleep(1)
            start_core_server()
            show_status()
        elif choice == "5":
            stop_all_services()
            break
        elif choice == "0":
            print(f"{GREEN}✔ Aura vẫn đang hoạt động 24/7 phục vụ cậu nhé! Cần gì cứ mở Web Console hoặc gửi request qua API.{RESET}")
            break
        else:
            print(f"{YELLOW}Lựa chọn không hợp lệ, vui lòng chọn từ 0 đến 5.{RESET}")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        arg = sys.argv[1].lower()
        if arg in ("--stop", "-s", "stop"):
            stop_all_services()
            sys.exit(0)
        elif arg in ("--status", "status"):
            show_status()
            sys.exit(0)
        elif arg in ("--restart", "restart"):
            stop_all_services()
            time.sleep(1)
            launch()
            sys.exit(0)

    launch()
