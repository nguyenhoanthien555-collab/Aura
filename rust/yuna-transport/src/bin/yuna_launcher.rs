#![forbid(unsafe_code)]

use std::{
    env, fs,
    io::{Read, Write},
    net::{Ipv4Addr, SocketAddrV4, TcpStream},
    path::{Path, PathBuf},
    process::{Command, ExitCode, Stdio},
    thread,
    time::{Duration, Instant},
};

use serde_json::{Value, json};

const LLM_PORT: u16 = 8088;
const CORE_PORT: u16 = 8012;
const STUDIO_URL: &str = "http://127.0.0.1:8012/studio";
const TIKTOK_STAGE_URL: &str =
    "http://127.0.0.1:8012/studio?output=transparent&mode=2d&camera=portrait&fps=30";
const DEFAULT_ACP_MODEL: &str = "gemini-4-hydrogen-low";

#[cfg(windows)]
const CREATE_NEW_CONSOLE: u32 = 0x0000_0010;

#[derive(Clone, Debug, PartialEq, Eq)]
enum Action {
    Start,
    Stop,
    Status,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum BrainMode {
    CloudAcp,
    LocalLlm,
}

impl BrainMode {
    fn as_str(self) -> &'static str {
        match self {
            Self::CloudAcp => "cloud_acp",
            Self::LocalLlm => "local_llm",
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum LlmProfile {
    UltraLight,
    StreamProfile,
    FullVram,
}

impl LlmProfile {
    fn as_flag(self) -> &'static str {
        match self {
            Self::UltraLight => "--ultra-light",
            Self::StreamProfile => "--stream-profile",
            Self::FullVram => "--full-vram",
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
struct LauncherArgs {
    action: Action,
    brain_mode: BrainMode,
    profile: LlmProfile,
    gpu_layers: Option<u32>,
    no_browser: bool,
    open_stage: bool,
}

fn parse_args<I, S>(args: I) -> Result<LauncherArgs, String>
where
    I: IntoIterator<Item = S>,
    S: AsRef<str>,
{
    let mut parsed = LauncherArgs {
        action: Action::Start,
        brain_mode: BrainMode::CloudAcp,
        profile: LlmProfile::UltraLight,
        gpu_layers: None,
        no_browser: false,
        open_stage: false,
    };

    let mut iter = args.into_iter();
    while let Some(raw) = iter.next() {
        match raw.as_ref() {
            "--stop" | "stop" => parsed.action = Action::Stop,
            "--status" | "status" => parsed.action = Action::Status,
            "--local-llm" => parsed.brain_mode = BrainMode::LocalLlm,
            "--cloud-acp" => parsed.brain_mode = BrainMode::CloudAcp,
            "--ultra-light" => parsed.profile = LlmProfile::UltraLight,
            "--stream-profile" => parsed.profile = LlmProfile::StreamProfile,
            "--full-vram" => parsed.profile = LlmProfile::FullVram,
            "--ngl" => {
                let v = iter
                    .next()
                    .ok_or_else(|| "--ngl requires a layer count (e.g. --ngl 37)".to_string())?;
                let layers = v
                    .as_ref()
                    .parse::<u32>()
                    .map_err(|e| format!("Invalid --ngl value: {e}"))?;
                parsed.gpu_layers = Some(layers);
            }
            "--no-browser" => parsed.no_browser = true,
            "--stage" => parsed.open_stage = true,
            "--help" | "-h" => {
                return Err(
                    "Usage: yuna_launcher [--cloud-acp|--local-llm] [--ultra-light|--stream-profile|--full-vram] [--ngl N] [--no-browser] [--stage] [--status] [--stop]"
                        .into(),
                );
            }
            other => return Err(format!("Unknown argument: {other}")),
        }
    }
    Ok(parsed)
}

fn http_status_is_ok(response_head: &str) -> bool {
    let Some(first_line) = response_head.lines().next() else {
        return false;
    };
    let mut parts = first_line.split_whitespace();
    let proto = parts.next().unwrap_or("");
    let code = parts.next().unwrap_or("");
    proto.starts_with("HTTP/") && code == "200"
}

fn probe_local_health(port: u16, path: &str) -> bool {
    let addr = SocketAddrV4::new(Ipv4Addr::LOCALHOST, port);
    let Ok(mut stream) = TcpStream::connect_timeout(&addr.into(), Duration::from_millis(300)) else {
        return false;
    };
    let _ = stream.set_read_timeout(Some(Duration::from_millis(300)));
    let _ = stream.set_write_timeout(Some(Duration::from_millis(300)));

    let req = format!("GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\n\r\n");
    if stream.write_all(req.as_bytes()).is_err() {
        return false;
    }
    let mut buf = [0u8; 256];
    let Ok(n) = stream.read(&mut buf) else {
        return false;
    };
    if n == 0 {
        return false;
    }
    let head = String::from_utf8_lossy(&buf[..n]);
    http_status_is_ok(&head)
}

fn probe_local_json(port: u16, path: &str) -> Option<Value> {
    let addr = SocketAddrV4::new(Ipv4Addr::LOCALHOST, port);
    let mut stream = TcpStream::connect_timeout(&addr.into(), Duration::from_millis(300)).ok()?;
    let _ = stream.set_read_timeout(Some(Duration::from_millis(400)));
    let _ = stream.set_write_timeout(Some(Duration::from_millis(300)));

    let req = format!("GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\n\r\n");
    stream.write_all(req.as_bytes()).ok()?;

    let mut raw = Vec::new();
    stream.read_to_end(&mut raw).ok()?;
    let text = String::from_utf8_lossy(&raw);
    let (head, body) = text.split_once("\r\n\r\n")?;
    if !http_status_is_ok(head) {
        return None;
    }
    serde_json::from_str(body.trim()).ok()
}

fn wait_for_health(port: u16, path: &str, timeout: Duration) -> bool {
    let deadline = Instant::now() + timeout;
    while Instant::now() < deadline {
        if probe_local_health(port, path) {
            return true;
        }
        thread::sleep(Duration::from_millis(250));
    }
    false
}

fn resolve_repo_root() -> PathBuf {
    if let Ok(exe) = env::current_exe()
        && let Some(release_dir) = exe.parent()
        && let Some(target_dir) = release_dir.parent()
        && let Some(root) = target_dir.parent()
        && root.join("Cargo.toml").is_file()
    {
        return root.to_path_buf();
    }
    env::current_dir().unwrap_or_else(|_| PathBuf::from("."))
}

fn spawn_detached(exe: &Path, args: &[&str], envs: &[(&str, &str)], cwd: &Path) -> std::io::Result<()> {
    let mut cmd = Command::new(exe);
    cmd.args(args)
        .current_dir(cwd)
        .stdin(Stdio::null())
        .stdout(Stdio::inherit())
        .stderr(Stdio::inherit());
    for (k, v) in envs {
        cmd.env(k, v);
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(CREATE_NEW_CONSOLE);
    }
    cmd.spawn().map(|_| ())
}

fn open_browser_url(url: &str) {
    #[cfg(windows)]
    {
        let _ = Command::new("cmd")
            .args(["/C", "start", "", url])
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .spawn();
    }
    #[cfg(not(windows))]
    {
        let _ = Command::new("xdg-open").arg(url).spawn();
    }
}

fn stop_services() -> ExitCode {
    println!("Stopping YUNA Core, Live Stage, LLM Gateway, and llama-server...");
    #[cfg(windows)]
    {
        for image in [
            "yuna-desktop-stage.exe",
            "yuna-transport.exe",
            "yuna_llm.exe",
            "llama-server.exe",
        ] {
            let _ = Command::new("taskkill")
                .args(["/F", "/IM", image])
                .stdout(Stdio::null())
                .stderr(Stdio::null())
                .status();
        }
    }
    println!("[OK] YUNA services stopped and GPU VRAM released.");
    ExitCode::SUCCESS
}

fn print_status() -> ExitCode {
    let llm_ready = probe_local_health(LLM_PORT, "/health");
    let core_ready = probe_local_health(CORE_PORT, "/api/health");
    let acp_json = core_ready
        .then(|| probe_local_json(CORE_PORT, "/api/acp/status"))
        .flatten();
    let local_llm_json = core_ready
        .then(|| probe_local_json(CORE_PORT, "/api/local-llm/status"))
        .flatten();

    let acp_enabled = acp_json
        .as_ref()
        .and_then(|v| v.get("enabled"))
        .and_then(Value::as_bool)
        .unwrap_or(false);
    let acp_connected = acp_json
        .as_ref()
        .and_then(|v| v.get("connected"))
        .and_then(Value::as_bool)
        .unwrap_or(false);
    let acp_ready = if acp_enabled {
        acp_connected || probe_local_health(CORE_PORT, "/api/ready")
    } else {
        false
    };
    let local_llm_loaded = local_llm_json
        .as_ref()
        .and_then(|v| v.get("state"))
        .and_then(Value::as_str)
        .is_some_and(|s| s == "ready")
        || llm_ready;
    let brain_mode = if acp_enabled {
        BrainMode::CloudAcp.as_str()
    } else if llm_ready {
        BrainMode::LocalLlm.as_str()
    } else {
        BrainMode::CloudAcp.as_str()
    };

    println!(
        "{}",
        json!({
            "brain_mode": brain_mode,
            "acp_ready": acp_ready,
            "local_llm_loaded": local_llm_loaded,
            "llm_8088_ready": llm_ready,
            "core_8012_ready": core_ready,
            "studio_url": STUDIO_URL,
            "tiktok_stage_url": TIKTOK_STAGE_URL,
        })
    );
    ExitCode::SUCCESS
}

fn run_start(opts: &LauncherArgs) -> ExitCode {
    let root = resolve_repo_root();
    let release_dir = root.join("target").join("release");
    let llm_bin = release_dir.join("yuna_llm.exe");
    let transport_bin = release_dir.join("yuna-transport.exe");

    if !transport_bin.is_file() {
        eprintln!(
            "[ERROR] Missing yuna-transport binary under {}\nRun: cargo build --locked --offline --release -p yuna-transport",
            release_dir.display()
        );
        return ExitCode::FAILURE;
    }
    if opts.brain_mode == BrainMode::LocalLlm && !llm_bin.is_file() {
        eprintln!(
            "[ERROR] Missing yuna_llm binary under {}\nRun: cargo build --locked --offline --release -p yuna-transport",
            release_dir.display()
        );
        return ExitCode::FAILURE;
    }

    let data_dir = root.join("data");
    if let Err(err) = fs::create_dir_all(&data_dir) {
        eprintln!("[ERROR] Failed to create data dir: {err}");
        return ExitCode::FAILURE;
    }

    let mind_db = data_dir.join("yuna_mind.db").to_string_lossy().into_owned();
    let studio_dir = root
        .join("web-studio")
        .join("dist")
        .to_string_lossy()
        .into_owned();

    match opts.brain_mode {
        BrainMode::CloudAcp => {
            println!("========================================================");
            println!("  YUNA v2.3 Launcher (Cloud-First AGY ACP, 0 MiB LLM VRAM)");
            println!("========================================================");

            if probe_local_health(CORE_PORT, "/api/health") {
                println!("[1/1] YUNA Core :{CORE_PORT} is already running.");
            } else {
                println!("[1/1] Starting YUNA Core (AGY ACP) on :{CORE_PORT} ...");
                let acp_workspace = root.join("Yuna-VTuber").to_string_lossy().into_owned();
                let envs: Vec<(&str, &str)> = vec![
                    ("NO_PROXY", "127.0.0.1,localhost"),
                    ("YUNA_TRANSPORT_PORT", "8012"),
                    ("YUNA_ACP_ENABLED", "1"),
                    ("YUNA_ACP_WORKSPACE", &acp_workspace),
                    ("YUNA_ACP_MODEL", DEFAULT_ACP_MODEL),
                    ("YUNA_ACP_DB", &mind_db),
                    ("YUNA_MIND_DB", &mind_db),
                    ("YUNA_LOCAL_LLM_IDLE_TIMEOUT_SECS", "300"),
                    ("YUNA_BRAIN_ENABLED", "0"),
                    ("YUNA_BRAIN_IDENTITY", "Yuna"),
                    ("YUNA_STUDIO_DIR", &studio_dir),
                    (
                        "YUNA_VRM_PATH",
                        r"D:\YUNA-VTuber\avatar\assets\aura_v0\yuna.vrm",
                    ),
                ];
                if let Err(err) = spawn_detached(&transport_bin, &[], &envs, &root) {
                    eprintln!("[ERROR] Failed to start yuna-transport.exe: {err}");
                    return ExitCode::FAILURE;
                }
                if wait_for_health(CORE_PORT, "/api/health", Duration::from_secs(20)) {
                    println!("[OK] YUNA Core (AGY ACP) :{CORE_PORT} is ready.");
                } else {
                    eprintln!("[WARN] Timed out waiting for :{CORE_PORT}/api/health.");
                }
            }
        }
        BrainMode::LocalLlm => {
            println!("========================================================");
            println!("  YUNA v2.2 Rust-Native Launcher (Legacy Local GLM-4)");
            println!("========================================================");

            let profile_flag = opts.profile.as_flag();
            let ngl_str = opts.gpu_layers.map(|n| n.to_string());
            let mut llm_args = vec![profile_flag];
            if let Some(ref ngl) = ngl_str {
                llm_args.push("--ngl");
                llm_args.push(ngl.as_str());
            }

            if probe_local_health(LLM_PORT, "/health") {
                println!("[1/2] Local LLM :{LLM_PORT} is already running.");
            } else {
                println!("[1/2] Starting Local LLM Gateway on :{LLM_PORT} ({profile_flag}) ...");
                if let Err(err) = spawn_detached(
                    &llm_bin,
                    &llm_args,
                    &[("NO_PROXY", "127.0.0.1,localhost")],
                    &root,
                ) {
                    eprintln!("[ERROR] Failed to start yuna_llm.exe: {err}");
                    return ExitCode::FAILURE;
                }
                if wait_for_health(LLM_PORT, "/health", Duration::from_secs(60)) {
                    println!("[OK] Local LLM :{LLM_PORT} is ready.");
                } else {
                    eprintln!("[WARN] Timed out waiting for :{LLM_PORT}/health.");
                }
            }

            if probe_local_health(CORE_PORT, "/api/health") {
                println!("[2/2] YUNA Core :{CORE_PORT} is already running.");
            } else {
                println!("[2/2] Starting YUNA Core and Web Studio on :{CORE_PORT} ...");
                let prompt_path = root.join("prompts").join("yuna-vtuber-vi.txt");
                let prompt_str = prompt_path.to_string_lossy().into_owned();
                let mut envs: Vec<(&str, &str)> = vec![
                    ("NO_PROXY", "127.0.0.1,localhost"),
                    ("YUNA_TRANSPORT_PORT", "8012"),
                    ("YUNA_LOCAL_PROVIDER_PORT", "8088"),
                    ("YUNA_LOCAL_PROVIDER_MODEL", "glm-4-9b-0414-abliterated"),
                    ("YUNA_LOCAL_PROVIDER_HISTORY", "1"),
                    ("YUNA_LOCAL_PROVIDER_CACHE_PROMPT", "1"),
                    ("YUNA_LOCAL_PROVIDER_WARM_PREFIX", "1"),
                    ("YUNA_LOCAL_PROVIDER_CONTEXT_WINDOW", "2048"),
                    ("YUNA_LOCAL_PROVIDER_TEMPERATURE", "0.45"),
                    ("YUNA_LOCAL_PROVIDER_TOP_P", "0.85"),
                    ("YUNA_LOCAL_PROVIDER_MIN_P", "0.08"),
                    ("YUNA_LOCAL_PROVIDER_REPEAT_PENALTY", "1.06"),
                    ("YUNA_LOCAL_PROVIDER_PRESENCE_PENALTY", "0.05"),
                    ("YUNA_LOCAL_PROVIDER_FREQUENCY_PENALTY", "0.05"),
                    ("YUNA_LOCAL_PROVIDER_MAX_TOKENS", "220"),
                    ("YUNA_BRAIN_ENABLED", "0"),
                    ("YUNA_BRAIN_IDENTITY", "Yuna"),
                    ("YUNA_MIND_DB", &mind_db),
                    ("YUNA_STUDIO_DIR", &studio_dir),
                    (
                        "YUNA_VRM_PATH",
                        r"D:\YUNA-VTuber\avatar\assets\aura_v0\yuna.vrm",
                    ),
                ];
                if prompt_path.is_file() {
                    envs.push(("YUNA_LOCAL_PROVIDER_SYSTEM_PROMPT_FILE", &prompt_str));
                }
                if let Err(err) = spawn_detached(&transport_bin, &[], &envs, &root) {
                    eprintln!("[ERROR] Failed to start yuna-transport.exe: {err}");
                    return ExitCode::FAILURE;
                }
                if wait_for_health(CORE_PORT, "/api/health", Duration::from_secs(20)) {
                    println!("[OK] YUNA Core :{CORE_PORT} is ready.");
                } else {
                    eprintln!("[WARN] Timed out waiting for :{CORE_PORT}/api/health.");
                }
            }
        }
    }

    println!();
    println!("Web Studio: {STUDIO_URL}");
    println!("TikTok Live Link (No-BG VRM): {TIKTOK_STAGE_URL}");
    println!("Tip for osu!: run `yuna_launcher.exe --no-browser` to save 300-500 MB Chrome RAM.");
    println!("Stop anytime: yuna_launcher.exe --stop");

    if !opts.no_browser {
        open_browser_url(STUDIO_URL);
    }
    if opts.open_stage {
        if let Some(stage_exe) = yuna_transport::stage_window::resolve_tauri_stage_exe() {
            let _ = spawn_detached(
                &stage_exe,
                &[
                    "--url",
                    TIKTOK_STAGE_URL,
                    "--width",
                    "540",
                    "--height",
                    "810",
                    "--title",
                    "YUNA Live Stage",
                ],
                &[("NO_PROXY", "127.0.0.1,localhost")],
                &root,
            );
        } else {
            open_browser_url(TIKTOK_STAGE_URL);
        }
    }
    ExitCode::SUCCESS
}

fn main() -> ExitCode {
    let parsed = match parse_args(env::args().skip(1)) {
        Ok(cfg) => cfg,
        Err(msg) => {
            println!("{msg}");
            return if msg.starts_with("Usage:") {
                ExitCode::SUCCESS
            } else {
                ExitCode::FAILURE
            };
        }
    };

    match parsed.action {
        Action::Stop => stop_services(),
        Action::Status => print_status(),
        Action::Start => run_start(&parsed),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_launcher_flags_and_modes() {
        assert_eq!(
            parse_args(Vec::<String>::new()).unwrap(),
            LauncherArgs {
                action: Action::Start,
                brain_mode: BrainMode::CloudAcp,
                profile: LlmProfile::UltraLight,
                gpu_layers: None,
                no_browser: false,
                open_stage: false,
            }
        );
        assert_eq!(
            parse_args([
                "--local-llm",
                "--full-vram",
                "--ngl",
                "37",
                "--no-browser",
                "--stage"
            ])
            .unwrap(),
            LauncherArgs {
                action: Action::Start,
                brain_mode: BrainMode::LocalLlm,
                profile: LlmProfile::FullVram,
                gpu_layers: Some(37),
                no_browser: true,
                open_stage: true,
            }
        );
        assert_eq!(
            parse_args(["--stream-profile"]).unwrap().profile,
            LlmProfile::StreamProfile
        );
        assert_eq!(parse_args(["--stop"]).unwrap().action, Action::Stop);
        assert_eq!(parse_args(["--status"]).unwrap().action, Action::Status);
        assert!(parse_args(["--bogus"]).is_err());
    }

    #[test]
    fn parses_http_200_health_responses() {
        assert!(http_status_is_ok("HTTP/1.1 200 OK\r\nContent-Length: 2\r\n"));
        assert!(!http_status_is_ok("HTTP/1.1 503 Service Unavailable\r\n"));
        assert!(!http_status_is_ok(""));
    }
}
