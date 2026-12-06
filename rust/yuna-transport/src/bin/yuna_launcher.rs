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

use serde_json::json;

const LLM_PORT: u16 = 8088;
const CORE_PORT: u16 = 8012;
const STUDIO_URL: &str = "http://127.0.0.1:8012/studio";
const TIKTOK_STAGE_URL: &str =
    "http://127.0.0.1:8012/studio?output=transparent&mode=2d&camera=portrait&fps=30";

#[cfg(windows)]
const CREATE_NEW_CONSOLE: u32 = 0x0000_0010;

#[derive(Clone, Debug, PartialEq, Eq)]
enum Action {
    Start,
    Stop,
    Status,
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
                    "Usage: yuna_launcher [--ultra-light|--stream-profile|--full-vram] [--ngl N] [--no-browser] [--stage] [--status] [--stop]"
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
    println!("Stopping YUNA Core, LLM Gateway, and llama-server...");
    #[cfg(windows)]
    {
        for image in ["yuna-transport.exe", "yuna_llm.exe", "llama-server.exe"] {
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
    println!(
        "{}",
        json!({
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

    if !llm_bin.is_file() || !transport_bin.is_file() {
        eprintln!(
            "[ERROR] Missing release binaries under {}\nRun: cargo build --locked --offline --release -p yuna-transport",
            release_dir.display()
        );
        return ExitCode::FAILURE;
    }

    let data_dir = root.join("data");
    if let Err(err) = fs::create_dir_all(&data_dir) {
        eprintln!("[ERROR] Failed to create data dir: {err}");
        return ExitCode::FAILURE;
    }

    println!("========================================================");
    println!("  YUNA v2.2 Rust-Native Launcher (Ultra-Light VRAM)");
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
        if let Err(err) = spawn_detached(&llm_bin, &llm_args, &[("NO_PROXY", "127.0.0.1,localhost")], &root) {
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
        let mind_db = data_dir.join("yuna_mind.db").to_string_lossy().into_owned();
        let studio_dir = root
            .join("web-studio")
            .join("dist")
            .to_string_lossy()
            .into_owned();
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

    println!();
    println!("Web Studio: {STUDIO_URL}");
    println!("TikTok Live Link (No-BG VRM): {TIKTOK_STAGE_URL}");
    println!("Tip for osu!: run `yuna_launcher.exe --no-browser` to save 300-500 MB Chrome RAM.");
    println!("Stop anytime: yuna_launcher.exe --stop");

    if !opts.no_browser {
        open_browser_url(STUDIO_URL);
        if opts.open_stage {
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
                profile: LlmProfile::UltraLight,
                gpu_layers: None,
                no_browser: false,
                open_stage: false,
            }
        );
        assert_eq!(
            parse_args(["--full-vram", "--ngl", "37", "--no-browser", "--stage"]).unwrap(),
            LauncherArgs {
                action: Action::Start,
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
