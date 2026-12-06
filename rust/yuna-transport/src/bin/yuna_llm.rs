use std::{
    env,
    io::{self, BufRead, BufReader},
    path::{Path, PathBuf},
    process::{Child, Command, ExitCode, Stdio},
    sync::{Arc, Mutex},
    time::{Duration, Instant},
};

use futures_util::StreamExt;
use serde::Deserialize;
use serde_json::{Value, json};
use yuna_transport::glm4_envelope::{self, Glm4Envelope};

const DEFAULT_MODEL_ALIAS: &str = "glm-4-9b-0414-abliterated";
const DEFAULT_HOST: &str = "127.0.0.1";
const DEFAULT_PORT: u16 = 8088;
const DEFAULT_LLAMA_SERVER: &str = r"C:\llama-cuda\llama-server.exe";
const DEFAULT_MODELS_DIR: &str = r"D:\YUNA\models";
const MIN_VRAM_FOR_8K_Q4KM_MIB: u64 = 6500;
const STREAM_PROFILE_VRAM_THRESHOLD_MIB: u64 = 6200;

const CANDIDATE_GGUFS: &[&str] = &[
    "glm-4-9b-0414-abliterated-Q4_K_M.gguf",
    "GLM-4-9B-0414-abliterated.i1-Q4_K_M.gguf",
    "glm-4-9b-0414-abliterated-Q4_K_S.gguf",
    "GLM-4-9B-0414-abliterated.i1-IQ4_XS.gguf",
    "glm-4-9b-0414-abliterated-Q3_K_L.gguf",
];

const STREAM_GGUFS: &[&str] = &[
    "glm-4-9b-0414-abliterated-Q4_K_S.gguf",
    "GLM-4-9B-0414-abliterated.i1-IQ4_XS.gguf",
    "glm-4-9b-0414-abliterated-Q3_K_L.gguf",
];

#[cfg(windows)]
mod win_job {
    use std::{ffi::c_void, io, os::windows::io::AsRawHandle, process::Child};

    type Handle = *mut c_void;
    const JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS: u32 = 9;
    const JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE: u32 = 0x0000_2000;

    #[repr(C)]
    struct IoCounters {
        read_operation_count: u64,
        write_operation_count: u64,
        other_operation_count: u64,
        read_transfer_count: u64,
        write_transfer_count: u64,
        other_transfer_count: u64,
    }

    #[repr(C)]
    struct JobObjectBasicLimitInformation {
        per_process_user_time_limit: i64,
        per_job_user_time_limit: i64,
        limit_flags: u32,
        minimum_working_set_size: usize,
        maximum_working_set_size: usize,
        active_process_limit: u32,
        affinity: usize,
        priority_class: u32,
        scheduling_class: u32,
    }

    #[repr(C)]
    struct JobObjectExtendedLimitInformation {
        basic_limit_information: JobObjectBasicLimitInformation,
        io_info: IoCounters,
        process_memory_limit: usize,
        job_memory_limit: usize,
        peak_process_memory_used: usize,
        peak_job_memory_used: usize,
    }

    unsafe extern "system" {
        fn CreateJobObjectW(lp_job_attributes: *const c_void, lp_name: *const u16) -> Handle;
        fn SetInformationJobObject(
            h_job: Handle,
            job_object_information_class: u32,
            lp_job_object_information: *const c_void,
            cb_job_object_information_length: u32,
        ) -> i32;
        fn AssignProcessToJobObject(h_job: Handle, h_process: Handle) -> i32;
        fn CloseHandle(h_object: Handle) -> i32;
    }

    pub struct JobObject {
        handle: Handle,
    }

    impl JobObject {
        pub fn create_kill_on_close() -> io::Result<Self> {
            // SAFETY: Passing null pointers requests an unnamed job object with default security.
            let handle = unsafe { CreateJobObjectW(std::ptr::null(), std::ptr::null()) };
            if handle.is_null() {
                return Err(io::Error::last_os_error());
            }
            let mut info: JobObjectExtendedLimitInformation = unsafe { std::mem::zeroed() };
            info.basic_limit_information.limit_flags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
            // SAFETY: `info` is validly initialized and sized for JobObjectExtendedLimitInformation.
            let ok = unsafe {
                SetInformationJobObject(
                    handle,
                    JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS,
                    (&raw const info).cast::<c_void>(),
                    std::mem::size_of::<JobObjectExtendedLimitInformation>() as u32,
                )
            };
            if ok == 0 {
                let err = io::Error::last_os_error();
                unsafe { CloseHandle(handle) };
                return Err(err);
            }
            Ok(Self { handle })
        }

        pub fn assign(&self, child: &Child) -> io::Result<()> {
            let proc_handle = child.as_raw_handle();
            // SAFETY: `self.handle` and `proc_handle` are valid OS handles owned by this process.
            let ok = unsafe { AssignProcessToJobObject(self.handle, proc_handle) };
            if ok == 0 {
                return Err(io::Error::last_os_error());
            }
            Ok(())
        }
    }

    impl Drop for JobObject {
        fn drop(&mut self) {
            if !self.handle.is_null() {
                // SAFETY: `self.handle` was created by CreateJobObjectW and has not been closed yet.
                unsafe { CloseHandle(self.handle) };
            }
        }
    }
}

#[cfg(not(windows))]
mod win_job {
    use std::{io, process::Child};

    pub struct JobObject;

    impl JobObject {
        pub fn create_kill_on_close() -> io::Result<Self> {
            Ok(Self)
        }
        pub fn assign(&self, _child: &Child) -> io::Result<()> {
            Ok(())
        }
    }
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum CommandMode {
    Serve,
    Probe,
    Bench,
}

struct CliArgs {
    mode: CommandMode,
    port: u16,
    host: String,
    model_path: Option<PathBuf>,
    llama_server: PathBuf,
    alias: String,
    ctx: Option<u32>,
    gpu_layers: Option<u32>,
    ultra_light: bool,
    stream_profile: bool,
    full_vram: bool,
    spawn_for_bench: bool,
}

impl Default for CliArgs {
    fn default() -> Self {
        Self {
            mode: CommandMode::Serve,
            port: DEFAULT_PORT,
            host: DEFAULT_HOST.to_owned(),
            model_path: None,
            llama_server: PathBuf::from(DEFAULT_LLAMA_SERVER),
            alias: DEFAULT_MODEL_ALIAS.to_owned(),
            ctx: None,
            gpu_layers: None,
            ultra_light: false,
            stream_profile: false,
            full_vram: false,
            spawn_for_bench: false,
        }
    }
}

fn parse_args() -> Result<CliArgs, String> {
    let mut args = CliArgs::default();
    let mut iter = env::args().skip(1);
    while let Some(arg) = iter.next() {
        match arg.as_str() {
            "serve" => args.mode = CommandMode::Serve,
            "--probe" | "probe" => args.mode = CommandMode::Probe,
            "--bench" | "bench" => args.mode = CommandMode::Bench,
            "--port" => {
                let v = iter.next().ok_or("--port requires a value")?;
                args.port = v
                    .parse::<u16>()
                    .map_err(|e| format!("invalid --port: {e}"))?;
            }
            "--host" => {
                args.host = iter.next().ok_or("--host requires a value")?;
            }
            "--model" => {
                args.model_path = Some(PathBuf::from(
                    iter.next().ok_or("--model requires a value")?,
                ));
            }
            "--llama-server" => {
                args.llama_server =
                    PathBuf::from(iter.next().ok_or("--llama-server requires a value")?);
            }
            "--alias" => {
                args.alias = iter.next().ok_or("--alias requires a value")?;
            }
            "--ctx" => {
                let v = iter.next().ok_or("--ctx requires a value")?;
                args.ctx = Some(
                    v.parse::<u32>()
                        .map_err(|e| format!("invalid --ctx: {e}"))?,
                );
            }
            "--ngl" => {
                let v = iter.next().ok_or("--ngl requires a value")?;
                args.gpu_layers = Some(
                    v.parse::<u32>()
                        .map_err(|e| format!("invalid --ngl: {e}"))?,
                );
            }
            "--ultra-light" => args.ultra_light = true,
            "--stream-profile" => args.stream_profile = true,
            "--full-vram" => args.full_vram = true,
            "--spawn" => args.spawn_for_bench = true,
            "-h" | "--help" => {
                println!(
                    "yuna_llm - Rust Local GLM-4 Gateway Supervisor\n\
                     Usage:\n  yuna_llm [serve|--probe|--bench] [--port 8088] [--model PATH] [--ctx 8192] [--ngl 99] [--ultra-light|--stream-profile|--full-vram] [--spawn]"
                );
                std::process::exit(0);
            }
            other => return Err(format!("unknown argument: {other}")),
        }
    }
    Ok(args)
}

fn query_free_vram_mib() -> Option<u64> {
    let output = Command::new("nvidia-smi")
        .args(["--query-gpu=memory.free", "--format=csv,noheader,nounits"])
        .output()
        .ok()?;
    if !output.status.success() {
        return None;
    }
    let text = String::from_utf8_lossy(&output.stdout);
    text.lines()
        .next()
        .and_then(|line| line.trim().parse::<u64>().ok())
}

fn resolve_model_path(
    explicit: Option<&Path>,
    stream_profile: bool,
    free_vram: Option<u64>,
) -> io::Result<PathBuf> {
    if let Some(path) = explicit {
        if path.is_file() {
            return Ok(path.to_path_buf());
        }
        return Err(io::Error::new(
            io::ErrorKind::NotFound,
            format!("model path not found: {}", path.display()),
        ));
    }
    let dir = Path::new(DEFAULT_MODELS_DIR);
    let prefer_stream = stream_profile
        || free_vram
            .is_some_and(|v| v < STREAM_PROFILE_VRAM_THRESHOLD_MIB && stream_file_exists(dir));
    let search_list = if prefer_stream {
        STREAM_GGUFS
    } else {
        CANDIDATE_GGUFS
    };
    for name in search_list {
        let candidate = dir.join(name);
        if candidate.is_file() {
            return Ok(candidate);
        }
    }
    for name in CANDIDATE_GGUFS {
        let candidate = dir.join(name);
        if candidate.is_file() {
            return Ok(candidate);
        }
    }
    Err(io::Error::new(
        io::ErrorKind::NotFound,
        format!("no GLM-4 GGUF found in {}", dir.display()),
    ))
}

fn stream_file_exists(dir: &Path) -> bool {
    STREAM_GGUFS.iter().any(|name| dir.join(name).is_file())
}

fn select_context_size(requested: Option<u32>, free_vram: Option<u64>, model_path: &Path) -> u32 {
    if let Some(ctx) = requested {
        return ctx;
    }
    let is_q4km = model_path
        .file_name()
        .and_then(|n| n.to_str())
        .is_some_and(|n| n.contains("Q4_K_M"));
    match free_vram {
        Some(vram) if is_q4km && vram < MIN_VRAM_FOR_8K_Q4KM_MIB => 4096,
        _ => 8192,
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct VramTuning {
    ctx: u32,
    kv_cache_type: &'static str,
    batch_size: u32,
    ubatch_size: u32,
    gpu_layers: u32,
    no_mmap: bool,
    no_warmup: bool,
}

fn select_stream_tuning(
    ultra_light: bool,
    stream_profile: bool,
    full_vram: bool,
    requested_ctx: Option<u32>,
    requested_ngl: Option<u32>,
    free_vram: Option<u64>,
    model_path: &Path,
) -> VramTuning {
    let ngl = requested_ngl.unwrap_or(99);
    if !full_vram && ultra_light {
        return VramTuning {
            ctx: requested_ctx.unwrap_or(2048),
            kv_cache_type: "q4_0",
            batch_size: 256,
            ubatch_size: 128,
            gpu_layers: ngl,
            no_mmap: true,
            no_warmup: true,
        };
    }
    let low_vram_stream = !full_vram
        && (stream_profile
            || free_vram.is_some_and(|vram| vram < STREAM_PROFILE_VRAM_THRESHOLD_MIB));
    if low_vram_stream {
        VramTuning {
            ctx: requested_ctx.unwrap_or(4096),
            kv_cache_type: "q4_0",
            batch_size: 512,
            ubatch_size: 256,
            gpu_layers: ngl,
            no_mmap: true,
            no_warmup: true,
        }
    } else {
        VramTuning {
            ctx: select_context_size(requested_ctx, free_vram, model_path),
            kv_cache_type: "q8_0",
            batch_size: 1024,
            ubatch_size: 512,
            gpu_layers: ngl,
            no_mmap: false,
            no_warmup: false,
        }
    }
}

struct ManagedServer {
    _job: win_job::JobObject,
    child: Child,
    logs: Arc<Mutex<Vec<String>>>,
}

impl Drop for ManagedServer {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

fn spawn_llama_server(
    args: &CliArgs,
    model_path: &Path,
    tuning: VramTuning,
) -> io::Result<ManagedServer> {
    if !args.llama_server.is_file() {
        return Err(io::Error::new(
            io::ErrorKind::NotFound,
            format!("llama-server not found: {}", args.llama_server.display()),
        ));
    }
    let job = win_job::JobObject::create_kill_on_close()?;
    let ngl_str = tuning.gpu_layers.to_string();
    let ctx_str = tuning.ctx.to_string();
    let batch_str = tuning.batch_size.to_string();
    let ubatch_str = tuning.ubatch_size.to_string();
    let port_str = args.port.to_string();
    let model_str = model_path.to_string_lossy();
    let mut spawn_args = vec![
        "-m",
        model_str.as_ref(),
        "--alias",
        args.alias.as_str(),
        "-np",
        "1",
        "-ngl",
        &ngl_str,
        "-fa",
        "on",
        "-ctk",
        tuning.kv_cache_type,
        "-ctv",
        tuning.kv_cache_type,
        "-c",
        &ctx_str,
        "-b",
        &batch_str,
        "-ub",
        &ubatch_str,
        "--jinja",
        "--cache-reuse",
        "256",
        "--repeat-penalty",
        "1.1",
        "--repeat-last-n",
        "64",
        "--host",
        args.host.as_str(),
        "--port",
        &port_str,
    ];
    if tuning.no_mmap {
        spawn_args.push("--no-mmap");
    }
    if tuning.no_warmup {
        spawn_args.push("--no-warmup");
    }

    let mut cmd = Command::new(&args.llama_server);
    cmd.args(spawn_args)
    .env(
        "LLAMA_ARG_CHAT_TEMPLATE_KWARGS",
        r#"{"enable_thinking":false}"#,
    )
    .stdout(Stdio::piped())
    .stderr(Stdio::piped());

    let mut child = cmd.spawn()?;
    job.assign(&child)?;

    let logs = Arc::new(Mutex::new(Vec::new()));
    if let Some(stdout) = child.stdout.take() {
        spawn_log_reader(stdout, Arc::clone(&logs));
    }
    if let Some(stderr) = child.stderr.take() {
        spawn_log_reader(stderr, Arc::clone(&logs));
    }
    Ok(ManagedServer {
        _job: job,
        child,
        logs,
    })
}

fn spawn_log_reader<R: io::Read + Send + 'static>(reader: R, logs: Arc<Mutex<Vec<String>>>) {
    std::thread::spawn(move || {
        let buf = BufReader::new(reader);
        for line in buf.lines().map_while(Result::ok) {
            if let Ok(mut guard) = logs.lock()
                && guard.len() < 4000
            {
                guard.push(line);
            }
        }
    });
}

#[derive(Deserialize)]
struct ModelsResponse {
    data: Vec<ModelRow>,
}

#[derive(Deserialize)]
struct ModelRow {
    id: String,
}

async fn wait_for_ready(
    client: &reqwest::Client,
    base_url: &str,
    timeout: Duration,
) -> Result<(), String> {
    let deadline = Instant::now() + timeout;
    loop {
        if let Ok(resp) = client.get(format!("{base_url}/health")).send().await
            && resp.status().is_success()
        {
            return Ok(());
        }
        if Instant::now() >= deadline {
            return Err(format!("timed out waiting for {base_url}/health"));
        }
        tokio::time::sleep(Duration::from_millis(400)).await;
    }
}

async fn run_probe(
    client: &reqwest::Client,
    base_url: &str,
    expected_alias: &str,
    server_logs: Option<&Arc<Mutex<Vec<String>>>>,
) -> Result<(), String> {
    let free_vram = query_free_vram_mib();
    println!(
        "VRAM preflight: {}",
        free_vram.map_or_else(|| "unavailable".to_owned(), |m| format!("{m} MiB free"))
    );

    let health = client
        .get(format!("{base_url}/health"))
        .send()
        .await
        .map_err(|e| format!("health request failed: {e}"))?;
    if !health.status().is_success() {
        return Err(format!("/health returned {}", health.status()));
    }

    let models_resp = client
        .get(format!("{base_url}/v1/models"))
        .send()
        .await
        .map_err(|e| format!("/v1/models failed: {e}"))?;
    if !models_resp.status().is_success() {
        return Err(format!("/v1/models returned {}", models_resp.status()));
    }
    let models: ModelsResponse = models_resp
        .json()
        .await
        .map_err(|e| format!("invalid /v1/models JSON: {e}"))?;
    let ids: Vec<&str> = models.data.iter().map(|m| m.id.as_str()).collect();
    if !ids.contains(&expected_alias) {
        return Err(format!(
            "/v1/models missing expected alias '{expected_alias}' (got: {ids:?})"
        ));
    }
    println!("/v1/models OK: {ids:?} (matches '{expected_alias}')");

    if let Ok(props_resp) = client.get(format!("{base_url}/props")).send().await
        && props_resp.status().is_success()
    {
        let props_text = props_resp.text().await.unwrap_or_default();
        let is_generic = glm4_envelope::is_generic_chat_format(&props_text);
        println!("Server /props generic_chat_format={is_generic}");
    }

    if let Some(logs) = server_logs {
        tokio::time::sleep(Duration::from_millis(200)).await;
        if let Ok(guard) = logs.lock() {
            println!("Captured llama-server log lines: {}", guard.len());
            for line in guard.iter() {
                let lower = line.to_ascii_lowercase();
                if lower.contains("offloaded")
                    || lower.contains("chat format")
                    || lower.contains("chat_format")
                    || lower.contains("cuda")
                    || lower.contains("mib")
                    || lower.contains("listening")
                {
                    println!("Log: {line}");
                }
            }
        }
    }
    Ok(())
}

async fn run_bench(client: &reqwest::Client, base_url: &str, model: &str) -> Result<(), String> {
    println!("--- Benchmark 1: Streaming TTFT & tok/s ---");
    let start = Instant::now();
    let mut first_token_at: Option<Duration> = None;
    let mut streamed_text = String::new();
    let mut timings: Option<Value> = None;

    let resp = client
        .post(format!("{base_url}/v1/chat/completions"))
        .json(&json!({
            "model": model,
            "messages": [
                {"role": "system", "content": "Bạn là Yuna, trả lời tự nhiên bằng tiếng Việt, xưng tớ/cậu."},
                {"role": "user", "content": "Chào Yuna, kể ngắn 2 câu về buổi tối hôm nay đi!"}
            ],
            "stream": true,
            "max_tokens": 96,
            "temperature": 0.6,
            "chat_template_kwargs": {"enable_thinking": false}
        }))
        .send()
        .await
        .map_err(|e| format!("stream request failed: {e}"))?;
    if !resp.status().is_success() {
        return Err(format!("stream HTTP {}", resp.status()));
    }
    let mut bytes_stream = resp.bytes_stream();
    let mut buf = String::new();
    while let Some(chunk) = bytes_stream.next().await {
        let chunk = chunk.map_err(|e| format!("stream chunk error: {e}"))?;
        buf.push_str(&String::from_utf8_lossy(&chunk));
        while let Some(pos) = buf.find('\n') {
            let line = buf[..pos].trim().to_owned();
            buf.drain(..=pos);
            if let Some(data) = line.strip_prefix("data: ") {
                if data.trim() == "[DONE]" {
                    continue;
                }
                if let Ok(val) = serde_json::from_str::<Value>(data) {
                    if let Some(t) = val.get("timings") {
                        timings = Some(t.clone());
                    }
                    if let Some(delta) = val["choices"][0]["delta"]["content"].as_str()
                        && !delta.is_empty()
                    {
                        if first_token_at.is_none() {
                            first_token_at = Some(start.elapsed());
                        }
                        streamed_text.push_str(delta);
                    }
                }
            }
        }
    }
    let total_elapsed = start.elapsed();
    let ttft_ms = first_token_at.unwrap_or(total_elapsed).as_secs_f64() * 1000.0;
    let predicted_n = timings
        .as_ref()
        .and_then(|t| t["predicted_n"].as_u64())
        .unwrap_or(0);
    let predicted_per_sec = timings
        .as_ref()
        .and_then(|t| t["predicted_per_second"].as_f64())
        .unwrap_or_else(|| {
            let gen_s = (total_elapsed - first_token_at.unwrap_or_default()).as_secs_f64();
            if gen_s > 0.0 && predicted_n > 0 {
                predicted_n as f64 / gen_s
            } else {
                0.0
            }
        });
    let think_leak = streamed_text.to_ascii_lowercase().contains("<think>");
    println!(
        "TTFT={ttft_ms:.1} ms | total={:.2}s | predicted_n={predicted_n} | tok/s={predicted_per_sec:.2} | think_leak={think_leak}",
        total_elapsed.as_secs_f64()
    );
    println!("Sample reply: {}", streamed_text.trim());
    if think_leak {
        return Err("detected <think> leak in streamed reply".to_owned());
    }

    println!("--- Benchmark 2: JSON Schema (REPLY_SCHEMA / vtuber_reply) ---");
    let reply_schema = json!({
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["reply", "skip"]},
            "answer": {"type": "string"},
            "emotion": {"type": "string", "enum": ["neutral", "happy", "surprised", "sad"]},
            "gesture": {"type": "string", "enum": ["none", "nod", "tilt", "shrug", "smile", "wave", "thanks"]},
            "topic": {"type": "string"}
        },
        "required": ["action", "answer", "emotion", "gesture", "topic"],
        "additionalProperties": false
    });
    let schema_resp = client
        .post(format!("{base_url}/v1/chat/completions"))
        .json(&json!({
            "model": model,
            "messages": [
                {"role": "system", "content": "Bạn là Yuna, AI VTuber nữ trưởng thành, ấm áp, dí dỏm nhẹ, xưng mình/bạn. Đáp ngắn gọn 1-2 câu tự nhiên, không lặp chữ. Chỉ xuất JSON hợp lệ theo schema."},
                {"role": "user", "content": "Hnay trc khi ngủ nhớ uống nc nha Yuna"}
            ],
            "stream": false,
            "max_tokens": 512,
            "temperature": 0.4,
            "repeat_penalty": 1.1,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "vtuber_reply", "strict": true, "schema": reply_schema}
            },
            "chat_template_kwargs": {"enable_thinking": false}
        }))
        .send()
        .await
        .map_err(|e| format!("REPLY_SCHEMA request failed: {e}"))?;
    if !schema_resp.status().is_success() {
        let status = schema_resp.status();
        let body = schema_resp.text().await.unwrap_or_default();
        return Err(format!("REPLY_SCHEMA HTTP {status}: {body}"));
    }
    let schema_json: Value = schema_resp
        .json()
        .await
        .map_err(|e| format!("invalid REPLY_SCHEMA response: {e}"))?;
    let raw_schema_content = schema_json["choices"][0]["message"]["content"]
        .as_str()
        .unwrap_or("");
    let parsed_reply: Value = serde_json::from_str(raw_schema_content).map_err(|e| {
        format!("REPLY_SCHEMA output is not valid JSON: {e} ({raw_schema_content})")
    })?;
    println!("REPLY_SCHEMA OK: {parsed_reply}");

    println!("--- Benchmark 3: Native Tool Calling vs GBNF Union Envelope ---");
    let native_tool_resp = client
        .post(format!("{base_url}/v1/chat/completions"))
        .json(&json!({
            "model": model,
            "messages": [
                {"role": "system", "content": "Call system_information when the user asks about CPU or OS."},
                {"role": "user", "content": "Check the host CPU count and OS using the tool."}
            ],
            "tools": [{
                "type": "function",
                "function": {
                    "name": "system_information",
                    "description": "Return host OS, arch, and logical CPU count.",
                    "parameters": {"type": "object", "properties": {}, "additionalProperties": false}
                }
            }],
            "stream": false,
            "max_tokens": 160,
            "temperature": 0.0,
            "chat_template_kwargs": {"enable_thinking": false}
        }))
        .send()
        .await
        .map_err(|e| format!("native tool request failed: {e}"))?;
    let native_status = native_tool_resp.status();
    let native_body: Value = native_tool_resp.json().await.unwrap_or_default();
    let native_tool_calls = native_body["choices"][0]["message"]["tool_calls"]
        .as_array()
        .map_or(0, Vec::len);
    println!(
        "Native --jinja tool_calls count: {native_tool_calls} (HTTP {native_status}, finish_reason={})",
        native_body["choices"][0]["finish_reason"]
    );

    let tools = vec!["system_information".to_owned(), "memory_search".to_owned()];
    let env_resp = client
        .post(format!("{base_url}/v1/chat/completions"))
        .json(&json!({
            "model": model,
            "messages": [
                {"role": "system", "content": glm4_envelope::system_instructions(&tools)},
                {"role": "user", "content": "Check host OS and CPU count using system_information."}
            ],
            "stream": false,
            "max_tokens": 256,
            "temperature": 0.0,
            "repeat_penalty": 1.1,
            "response_format": glm4_envelope::response_format(&tools),
            "chat_template_kwargs": {"enable_thinking": false}
        }))
        .send()
        .await
        .map_err(|e| format!("GBNF union envelope request failed: {e}"))?;
    if !env_resp.status().is_success() {
        let status = env_resp.status();
        let body = env_resp.text().await.unwrap_or_default();
        return Err(format!("GBNF union envelope HTTP {status}: {body}"));
    }
    let env_json: Value = env_resp
        .json()
        .await
        .map_err(|e| format!("invalid GBNF envelope JSON: {e}"))?;
    let raw_env = env_json["choices"][0]["message"]["content"]
        .as_str()
        .unwrap_or("");
    let parsed_env = glm4_envelope::parse_envelope(raw_env, &tools)
        .map_err(|e| format!("GBNF envelope parse error: {e} ({raw_env})"))?;
    match parsed_env {
        Glm4Envelope::CallTool { tool, tool_args } => {
            println!("GBNF Union Envelope Tool Call OK: tool={tool}, tool_args={tool_args:?}");
        }
        Glm4Envelope::Reply { reply } => {
            println!(
                "GBNF Union Envelope parsed Reply (expected CallTool for tool prompt): {reply}"
            );
        }
    }
    Ok(())
}

#[tokio::main]
async fn main() -> ExitCode {
    let args = match parse_args() {
        Ok(a) => a,
        Err(e) => {
            eprintln!("error: {e}");
            return ExitCode::from(2);
        }
    };
    let base_url = format!("http://{}:{}", args.host, args.port);
    let client = match reqwest::Client::builder()
        .no_proxy()
        .timeout(Duration::from_secs(60))
        .build()
    {
        Ok(c) => c,
        Err(e) => {
            eprintln!("failed to create HTTP client: {e}");
            return ExitCode::from(1);
        }
    };

    let free_vram = query_free_vram_mib();
    match args.mode {
        CommandMode::Serve => {
            let model_path = match resolve_model_path(
                args.model_path.as_deref(),
                (args.ultra_light || args.stream_profile) && !args.full_vram,
                free_vram,
            ) {
                Ok(p) => p,
                Err(e) => {
                    eprintln!("model resolution failed: {e}");
                    return ExitCode::from(1);
                }
            };
            let tuning = select_stream_tuning(
                args.ultra_light,
                args.stream_profile,
                args.full_vram,
                args.ctx,
                args.gpu_layers,
                free_vram,
                &model_path,
            );
            println!(
                "Starting llama-server: model={} alias={} ctx={} kv={} ngl={} batch={}/{} no_mmap={} vram_free_mib={:?}",
                model_path.display(),
                args.alias,
                tuning.ctx,
                tuning.kv_cache_type,
                tuning.gpu_layers,
                tuning.batch_size,
                tuning.ubatch_size,
                tuning.no_mmap,
                free_vram
            );
            let mut server = match spawn_llama_server(&args, &model_path, tuning) {
                Ok(s) => s,
                Err(e) => {
                    eprintln!("failed to spawn llama-server: {e}");
                    return ExitCode::from(1);
                }
            };
            if let Err(e) = wait_for_ready(&client, &base_url, Duration::from_secs(90)).await {
                eprintln!("{e}");
                return ExitCode::from(1);
            }
            if let Err(e) = run_probe(&client, &base_url, &args.alias, Some(&server.logs)).await {
                eprintln!("probe failed: {e}");
                return ExitCode::from(1);
            }
            println!("yuna_llm ready at {base_url}/v1 (Ctrl+C to stop)");
            let _ = tokio::signal::ctrl_c().await;
            let _ = server.child.kill();
            ExitCode::SUCCESS
        }
        CommandMode::Probe => match run_probe(&client, &base_url, &args.alias, None).await {
            Ok(()) => ExitCode::SUCCESS,
            Err(e) => {
                eprintln!("probe failed: {e}");
                ExitCode::from(1)
            }
        },
        CommandMode::Bench => {
            let _spawned = if args.spawn_for_bench {
                let model_path = match resolve_model_path(
                    args.model_path.as_deref(),
                    (args.ultra_light || args.stream_profile) && !args.full_vram,
                    free_vram,
                ) {
                    Ok(p) => p,
                    Err(e) => {
                        eprintln!("model resolution failed: {e}");
                        return ExitCode::from(1);
                    }
                };
                let tuning = select_stream_tuning(
                    args.ultra_light,
                    args.stream_profile,
                    args.full_vram,
                    args.ctx,
                    args.gpu_layers,
                    free_vram,
                    &model_path,
                );
                println!(
                    "Spawning ephemeral llama-server: model={} alias={} ctx={} kv={} ngl={} batch={}/{} vram_free_mib={:?}",
                    model_path.display(),
                    args.alias,
                    tuning.ctx,
                    tuning.kv_cache_type,
                    tuning.gpu_layers,
                    tuning.batch_size,
                    tuning.ubatch_size,
                    free_vram
                );
                let s = match spawn_llama_server(&args, &model_path, tuning) {
                    Ok(s) => s,
                    Err(e) => {
                        eprintln!("failed to spawn llama-server: {e}");
                        return ExitCode::from(1);
                    }
                };
                if let Err(e) = wait_for_ready(&client, &base_url, Duration::from_secs(90)).await {
                    eprintln!("{e}");
                    return ExitCode::from(1);
                }
                if let Err(e) = run_probe(&client, &base_url, &args.alias, Some(&s.logs)).await {
                    eprintln!("probe failed: {e}");
                    return ExitCode::from(1);
                }
                Some(s)
            } else {
                None
            };
            match run_bench(&client, &base_url, &args.alias).await {
                Ok(()) => ExitCode::SUCCESS,
                Err(e) => {
                    eprintln!("bench failed: {e}");
                    ExitCode::from(1)
                }
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn context_size_drops_to_4096_only_when_q4km_and_vram_below_6500() {
        let q4km = Path::new(r"D:\YUNA\models\glm-4-9b-0414-abliterated-Q4_K_M.gguf");
        let q4ks = Path::new(r"D:\YUNA\models\glm-4-9b-0414-abliterated-Q4_K_S.gguf");
        assert_eq!(select_context_size(None, Some(6665), q4km), 8192);
        assert_eq!(select_context_size(None, Some(6424), q4km), 4096);
        assert_eq!(select_context_size(None, Some(6424), q4ks), 8192);
        assert_eq!(select_context_size(Some(4096), Some(8000), q4km), 4096);
    }

    #[test]
    fn stream_tuning_uses_q4_kv_and_4096_ctx_when_stream_profile_active() {
        let q4ks = Path::new(r"D:\YUNA\models\glm-4-9b-0414-abliterated-Q4_K_S.gguf");
        let stream = select_stream_tuning(false, true, false, None, None, Some(6400), q4ks);
        assert_eq!(
            stream,
            VramTuning {
                ctx: 4096,
                kv_cache_type: "q4_0",
                batch_size: 512,
                ubatch_size: 256,
                gpu_layers: 99,
                no_mmap: true,
                no_warmup: true,
            }
        );
        let forced_full = select_stream_tuning(true, true, true, None, None, Some(5000), q4ks);
        assert_eq!(forced_full.kv_cache_type, "q8_0");
        assert_eq!(forced_full.ctx, 8192);
        assert!(!forced_full.no_mmap);
    }

    #[test]
    fn ultra_light_tuning_uses_2048_ctx_q4_kv_and_no_mmap() {
        let q4ks = Path::new(r"D:\YUNA\models\glm-4-9b-0414-abliterated-Q4_K_S.gguf");
        let ultra = select_stream_tuning(true, false, false, None, Some(37), Some(6400), q4ks);
        assert_eq!(
            ultra,
            VramTuning {
                ctx: 2048,
                kv_cache_type: "q4_0",
                batch_size: 256,
                ubatch_size: 128,
                gpu_layers: 37,
                no_mmap: true,
                no_warmup: true,
            }
        );
    }
}
