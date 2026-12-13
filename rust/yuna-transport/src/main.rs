use std::{env, error::Error, io, net::Ipv4Addr, path::PathBuf, sync::Arc, time::Duration};

use tokio::net::TcpListener;
use yuna_brain::{
    composer::BrainConfig,
    mood::{Mood, parse_mood},
    persona::parse_style,
};
use yuna_transport::{
    AppConfig, Provider, Transport,
    acp_provider::{AgyAcpProvider, DEFAULT_ACP_MODEL},
    brain_runtime::NativeBrain,
    bridge::ChatBridge,
    conversation_manager::ConversationManager,
    fixture::FixtureProvider,
    local_inference::{
        DEFAULT_LOCAL_LLM_IDLE_TIMEOUT_SECS, LocalLlmConfig, OnDemandLocalLlm,
    },
    local_provider::{LocalProvider, SamplingConfig},
};

type SharedProvider = Arc<dyn Provider>;

struct BrainEnv {
    enabled: bool,
    config: BrainConfig,
    initial_mood: Mood,
    memory_db: Option<PathBuf>,
    agent_enabled: bool,
    agent_db: Option<PathBuf>,
    agent_workspace: Option<PathBuf>,
    agent_allowed_tools: Vec<String>,
}

struct BridgeOptions {
    port: u16,
    android_reads: bool,
    android_notifications: bool,
    android_sync_writes: bool,
    android_memory_writes: bool,
    android_settings_writes: bool,
    android_screen: bool,
    android_device: bool,
}

impl BridgeOptions {
    fn build(&self) -> io::Result<ChatBridge> {
        let mut bridge = ChatBridge::new(self.port)?;
        if self.android_reads {
            bridge = bridge.with_android_reads();
        }
        if self.android_notifications {
            bridge = bridge.with_android_notifications();
        }
        if self.android_sync_writes {
            bridge = bridge.with_android_sync_writes();
        }
        if self.android_memory_writes {
            bridge = bridge.with_android_memory_writes();
        }
        if self.android_settings_writes {
            bridge = bridge.with_android_settings_writes();
        }
        if self.android_screen {
            bridge = bridge.with_android_screen();
        }
        if self.android_device {
            bridge = bridge.with_android_device();
        }
        Ok(bridge)
    }
}

#[tokio::main]
async fn main() -> Result<(), Box<dyn Error>> {
    // Enable Per-Monitor DPI Awareness v2 before any Win32 window/cursor coordinate query
    // so `osu!lazer` playfield coordinates match physical pixels across 100%/125%/150% DPI scaling.
    let _ = yuna_world::game_engine::osu_state::enable_process_dpi_awareness();
    tracing_subscriber::fmt().with_target(false).try_init().ok();
    let port = match env::var("YUNA_TRANSPORT_PORT") {
        Ok(value) => value.parse::<u16>()?,
        Err(env::VarError::NotPresent) => 8012,
        Err(error) => return Err(error.into()),
    };
    let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, port)).await?;
    let address = listener.local_addr()?;
    let bridge_port = optional_env("YUNA_TRANSPORT_UPSTREAM_PORT")?;
    let hybrid = bool_env("YUNA_TRANSPORT_HYBRID", false)?;
    if hybrid && bridge_port.is_none() {
        return Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            "YUNA_TRANSPORT_HYBRID requires YUNA_TRANSPORT_UPSTREAM_PORT",
        )
        .into());
    }
    let bridge_options = match &bridge_port {
        Some(value) => Some(BridgeOptions {
            port: value.parse::<u16>()?,
            android_reads: bridge_option("YUNA_TRANSPORT_ANDROID_READS", true)?,
            android_notifications: bridge_option("YUNA_TRANSPORT_ANDROID_NOTIFICATIONS", true)?,
            android_sync_writes: bridge_option("YUNA_TRANSPORT_ANDROID_SYNC_WRITES", true)?,
            android_memory_writes: bridge_option("YUNA_TRANSPORT_ANDROID_MEMORY_WRITES", true)?,
            android_settings_writes: bridge_option("YUNA_TRANSPORT_ANDROID_SETTINGS_WRITES", true)?,
            android_screen: bridge_option("YUNA_TRANSPORT_ANDROID_SCREEN", true)?,
            android_device: bridge_option("YUNA_TRANSPORT_ANDROID_DEVICE", true)?,
        }),
        None => {
            bridge_option("YUNA_TRANSPORT_ANDROID_READS", false)?;
            bridge_option("YUNA_TRANSPORT_ANDROID_NOTIFICATIONS", false)?;
            bridge_option("YUNA_TRANSPORT_ANDROID_SYNC_WRITES", false)?;
            bridge_option("YUNA_TRANSPORT_ANDROID_MEMORY_WRITES", false)?;
            bridge_option("YUNA_TRANSPORT_ANDROID_SETTINGS_WRITES", false)?;
            bridge_option("YUNA_TRANSPORT_ANDROID_SCREEN", false)?;
            bridge_option("YUNA_TRANSPORT_ANDROID_DEVICE", false)?;
            None
        }
    };
    let groq_model = optional_env("YUNA_GROQ_MODEL")?;
    let groq_prompt = env::var_os("YUNA_GROQ_SYSTEM_PROMPT_FILE").map(PathBuf::from);
    let gemini_model = optional_env("YUNA_GEMINI_MODEL")?;
    let gemini_prompt = env::var_os("YUNA_GEMINI_SYSTEM_PROMPT_FILE").map(PathBuf::from);
    let gemini_history = gemini_option("YUNA_GEMINI_HISTORY", gemini_model.is_some())?;
    let gemini_vision = gemini_option("YUNA_GEMINI_VISION", gemini_model.is_some())?;
    let gemini_fallback = match (
        optional_env("YUNA_GEMINI_FALLBACK_LOCAL_PORT")?,
        optional_env("YUNA_GEMINI_FALLBACK_LOCAL_MODEL")?,
    ) {
        (None, None) => None,
        (Some(port), Some(model)) if gemini_model.is_some() => Some((port.parse::<u16>()?, model)),
        _ => {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "Gemini fallback requires Gemini mode and both local fallback settings",
            )
            .into());
        }
    };
    if gemini_prompt.is_some() && gemini_model.is_none() {
        return Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            "Gemini system prompt requires YUNA_GEMINI_MODEL",
        )
        .into());
    }
    if groq_prompt.is_some() && groq_model.is_none() {
        return Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            "Groq system prompt requires YUNA_GROQ_MODEL",
        )
        .into());
    }
    let model_port = optional_env("YUNA_LOCAL_PROVIDER_PORT")?;
    let model = optional_env("YUNA_LOCAL_PROVIDER_MODEL")?;
    let fallback_port = optional_env("YUNA_LOCAL_PROVIDER_FALLBACK_PORT")?;
    let fallback_model = optional_env("YUNA_LOCAL_PROVIDER_FALLBACK_MODEL")?;
    let cache_prompt = match optional_env("YUNA_LOCAL_PROVIDER_CACHE_PROMPT")?.as_deref() {
        None => None,
        Some("0") => Some(false),
        Some("1") => Some(true),
        _ => {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "YUNA_LOCAL_PROVIDER_CACHE_PROMPT must be 0 or 1",
            )
            .into());
        }
    };
    let system_prompt = env::var_os("YUNA_LOCAL_PROVIDER_SYSTEM_PROMPT_FILE").map(PathBuf::from);
    let persona = bool_env("YUNA_LOCAL_PROVIDER_PERSONA", false)?;
    let warm_prefix = match optional_env("YUNA_LOCAL_PROVIDER_WARM_PREFIX")?.as_deref() {
        None | Some("0") => false,
        Some("1") if system_prompt.is_some() && cache_prompt != Some(false) => true,
        _ => {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "local prefix warmup requires the system prompt file and prompt caching",
            )
            .into());
        }
    };
    let context_window = optional_env("YUNA_LOCAL_PROVIDER_CONTEXT_WINDOW")?
        .map(|value| value.parse::<u32>())
        .transpose()?;
    let direct_token_count = match optional_env("YUNA_LOCAL_PROVIDER_DIRECT_TOKEN_COUNT")?
        .as_deref()
    {
        None | Some("0") => false,
        Some("1") if context_window.is_some() => true,
        _ => {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "direct token counting requires YUNA_LOCAL_PROVIDER_CONTEXT_WINDOW and a value of 0 or 1",
            )
            .into());
        }
    };
    let vision = bool_env("YUNA_LOCAL_PROVIDER_VISION", false)?;
    let legacy_transcript = env::var_os("YUNA_LOCAL_PROVIDER_LEGACY_MEMORY_DB").map(PathBuf::from);
    let write_transcript = match optional_env("YUNA_LOCAL_PROVIDER_WRITE_TRANSCRIPT")?.as_deref() {
        None | Some("0") => false,
        Some("1") if legacy_transcript.is_some() => true,
        _ => {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "transcript writes require YUNA_LOCAL_PROVIDER_LEGACY_MEMORY_DB",
            )
            .into());
        }
    };
    let retain_history = bool_env("YUNA_LOCAL_PROVIDER_HISTORY", false)?;
    let acp_enabled = bool_env("YUNA_ACP_ENABLED", false)?;
    let acp_workspace = optional_env("YUNA_ACP_WORKSPACE")?
        .filter(|s| !s.trim().is_empty())
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from("Yuna-VTuber"));
    let acp_model = optional_env("YUNA_ACP_MODEL")?
        .filter(|s| !s.trim().is_empty())
        .unwrap_or_else(|| DEFAULT_ACP_MODEL.to_owned());
    let acp_db = env::var_os("YUNA_ACP_DB")
        .map(PathBuf::from)
        .or_else(|| env::var_os("YUNA_MIND_DB").map(PathBuf::from))
        .unwrap_or_else(|| PathBuf::from("data/yuna_mind.db"));
    let local_llm_idle_timeout_secs = optional_env("YUNA_LOCAL_LLM_IDLE_TIMEOUT_SECS")?
        .map(|v| v.parse::<u64>())
        .transpose()?
        .unwrap_or(DEFAULT_LOCAL_LLM_IDLE_TIMEOUT_SECS)
        .max(1);
    let brain_env = parse_brain_env(legacy_transcript.as_ref())?;
    let local_options = model_port.is_some()
        || persona
        || model.is_some()
        || fallback_port.is_some()
        || fallback_model.is_some()
        || cache_prompt.is_some()
        || system_prompt.is_some()
        || context_window.is_some()
        || vision
        || legacy_transcript.is_some()
        || retain_history;
    let native_modes = [
        acp_enabled,
        local_options,
        groq_model.is_some(),
        gemini_model.is_some(),
    ];
    let active_native_count = native_modes.into_iter().filter(|enabled| *enabled).count();
    if active_native_count > 1 || (!hybrid && bridge_port.is_some() && active_native_count > 0) {
        return Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            "select one of FastAPI bridge, Antigravity ACP, local inference, Groq, or Gemini (or set YUNA_TRANSPORT_HYBRID=1 with one native provider)",
        )
        .into());
    }
    if let Some(opts) = &bridge_options
        && !hybrid
    {
        let bridge = opts.build()?;
        tracing::info!(%address, mode = "fastapi", "chat transport listening");
        bridge.serve(listener, stop()).await?;
        return Ok(());
    }
    let hybrid_bridge = match &bridge_options {
        Some(opts) if hybrid => {
            if opts.port == address.port() {
                return Err(io::Error::new(
                    io::ErrorKind::InvalidInput,
                    "transport and hybrid upstream ports must differ",
                )
                .into());
            }
            Some(opts.build()?)
        }
        _ => None,
    };
    let auth_token = match env::var("YUNA_TRANSPORT_TOKEN") {
        Ok(token) => (!token.is_empty()).then_some(token),
        Err(env::VarError::NotPresent) => None,
        Err(env::VarError::NotUnicode(_)) => {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "invalid transport token encoding",
            )
            .into());
        }
    };
    let config = AppConfig {
        auth_token,
        retain_history: retain_history || gemini_history,
        ..AppConfig::default()
    };
    if acp_enabled {
        return serve_acp(
            listener,
            config,
            acp_workspace,
            acp_model,
            acp_db,
            local_llm_idle_timeout_secs,
            brain_env,
            hybrid_bridge,
        )
        .await;
    }
    if let Some(model) = gemini_model {
        #[cfg(feature = "cloud-gemini")]
        return serve_gemini(
            listener,
            config,
            model,
            gemini_prompt,
            gemini_vision,
            gemini_fallback,
            brain_env,
            hybrid_bridge,
        )
        .await;
        #[cfg(not(feature = "cloud-gemini"))]
        {
            let _ = (
                model,
                gemini_vision,
                gemini_fallback,
                brain_env,
                hybrid_bridge,
            );
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "Gemini requires the cloud-gemini build feature",
            )
            .into());
        }
    }
    if let Some(model) = groq_model {
        #[cfg(feature = "cloud-groq")]
        return serve_groq(
            listener,
            config,
            model,
            groq_prompt,
            brain_env,
            hybrid_bridge,
        )
        .await;
        #[cfg(not(feature = "cloud-groq"))]
        {
            let _ = (model, brain_env, hybrid_bridge);
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "Groq requires the cloud-groq build feature",
            )
            .into());
        }
    }
    let (provider, fallback, static_system): (
        SharedProvider,
        Option<SharedProvider>,
        Option<Arc<str>>,
    ) = match (model_port, model) {
        (None, None)
            if system_prompt.is_none()
                && !persona
                && context_window.is_none()
                && !retain_history
                && !vision
                && legacy_transcript.is_none()
                && fallback_port.is_none()
                && cache_prompt.is_none()
                && fallback_model.is_none() =>
        {
            (Arc::new(FixtureProvider), None, None)
        }
        (Some(value), Some(model)) => {
            let provider_port = value.parse::<u16>()?;
            if address.port() == provider_port {
                return Err(io::Error::new(
                    io::ErrorKind::InvalidInput,
                    "transport and provider ports must differ",
                )
                .into());
            }
            let sampling = SamplingConfig {
                temperature: optional_env("YUNA_LOCAL_PROVIDER_TEMPERATURE")?
                    .map(|v| v.parse::<f32>())
                    .transpose()?,
                top_p: optional_env("YUNA_LOCAL_PROVIDER_TOP_P")?
                    .map(|v| v.parse::<f32>())
                    .transpose()?,
                min_p: optional_env("YUNA_LOCAL_PROVIDER_MIN_P")?
                    .map(|v| v.parse::<f32>())
                    .transpose()?,
                repeat_penalty: optional_env("YUNA_LOCAL_PROVIDER_REPEAT_PENALTY")?
                    .map(|v| v.parse::<f32>())
                    .transpose()?,
                presence_penalty: optional_env("YUNA_LOCAL_PROVIDER_PRESENCE_PENALTY")?
                    .map(|v| v.parse::<f32>())
                    .transpose()?,
                frequency_penalty: optional_env("YUNA_LOCAL_PROVIDER_FREQUENCY_PENALTY")?
                    .map(|v| v.parse::<f32>())
                    .transpose()?,
                max_tokens: optional_env("YUNA_LOCAL_PROVIDER_MAX_TOKENS")?
                    .map(|v| v.parse::<u32>())
                    .transpose()?,
            };
            let provider = LocalProvider::new(provider_port, model)?
                .with_persona(persona)
                .with_vision(vision)
                .with_sampling(sampling)
                .with_prompt_cache(if warm_prefix {
                    Some(true)
                } else {
                    cache_prompt
                });
            let provider = match context_window {
                Some(tokens) => provider.with_context_window(tokens)?,
                None => provider,
            };
            let provider = if direct_token_count {
                provider.with_direct_token_count()
            } else {
                provider
            };
            let provider = match system_prompt {
                Some(path) => provider.with_system_prompt_file(&path)?,
                None => provider,
            };
            let static_system = provider.system_prompt_snapshot();
            let fallback: Option<SharedProvider> = match (fallback_port, fallback_model) {
                (None, None) => None,
                (Some(value), Some(model)) => {
                    let port = value.parse::<u16>()?;
                    if port == address.port() || port == provider_port {
                        return Err(io::Error::new(
                            io::ErrorKind::InvalidInput,
                            "transport and local provider ports must be distinct",
                        )
                        .into());
                    }
                    Some(Arc::new(provider.secondary(port, model)?))
                }
                _ => {
                    return Err(io::Error::new(
                        io::ErrorKind::InvalidInput,
                        "configure both local fallback port and model",
                    )
                    .into());
                }
            };
            if warm_prefix {
                let started = std::time::Instant::now();
                match tokio::time::timeout(Duration::from_secs(15), provider.warm_prefix()).await {
                    Ok(Ok(())) => tracing::info!(
                        elapsed_ms = started.elapsed().as_millis(),
                        "local prompt prefix warmed"
                    ),
                    _ => tracing::warn!("local prompt prefix warmup unavailable"),
                }
            }
            (Arc::new(provider), fallback, static_system)
        }
        _ => {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "configure both YUNA_LOCAL_PROVIDER_PORT and YUNA_LOCAL_PROVIDER_MODEL",
            )
            .into());
        }
    };
    let provider_id = provider.identity().id.to_owned();
    let mut transport = Transport::new(config, provider);
    if let Some(fallback) = fallback {
        transport = transport.with_fallback(fallback);
    }
    if let Some(path) = legacy_transcript {
        transport = if write_transcript {
            transport.with_persisted_transcript(&path).await?
        } else {
            transport.with_legacy_transcript(&path).await?
        };
    }
    transport = attach_brain_and_bridge(transport, brain_env, static_system, hybrid_bridge).await?;
    transport.stage_window().set_port(address.port());
    tracing::info!(
        %address,
        provider = provider_id,
        hybrid = bridge_options.is_some(),
        "chat transport listening"
    );
    transport.serve(listener, stop()).await?;
    Ok(())
}

async fn attach_brain_and_bridge(
    mut transport: Transport,
    brain_env: BrainEnv,
    static_system: Option<Arc<str>>,
    hybrid_bridge: Option<ChatBridge>,
) -> io::Result<Transport> {
    let mut memory_reader = None;
    if brain_env.enabled {
        let mut brain = NativeBrain::new(brain_env.config, static_system, brain_env.initial_mood);
        if let Some(db) = &brain_env.memory_db {
            brain = brain.with_memory_db(db).await;
        }
        memory_reader = brain.memory_reader();
        transport = transport.with_brain(Arc::new(brain));
    }
    let mind_db_path = env::var_os("YUNA_MIND_DB")
        .map(PathBuf::from)
        .or_else(|| brain_env.memory_db.clone())
        .or_else(|| brain_env.agent_db.clone());
    if let Some(ref db_path) = mind_db_path {
        transport = transport.with_mind_db(db_path).await?;
    }
    if let Some(raw_level) = optional_env("YUNA_MIND_AUTONOMY")? {
        let level = yuna_agent::autonomy_dial::AutonomyLevel::parse(&raw_level).ok_or_else(|| {
            io::Error::new(
                io::ErrorKind::InvalidInput,
                "YUNA_MIND_AUTONOMY must be one of L0, L1, L2, L3, L4",
            )
        })?;
        transport.mind().set_autonomy_level(level).await;
    }
    if brain_env.agent_enabled {
        let db_path = brain_env.agent_db.ok_or_else(|| {
            io::Error::new(
                io::ErrorKind::InvalidInput,
                "YUNA_AGENT_ENABLED=1 requires YUNA_AGENT_DB",
            )
        })?;
        let mut registry = yuna_agent::executor::ToolRegistry::new();
        yuna_agent::builtins::register_default_tools(
            &mut registry,
            brain_env.agent_workspace,
            memory_reader,
        );
        if let Some(core_store) = transport.mind().core_blocks_store().await {
            yuna_agent::builtins::register_core_memory_tools(&mut registry, core_store);
        }
        let mut policy = yuna_agent::policy::ToolPolicy {
            enabled: true,
            ..yuna_agent::policy::ToolPolicy::default()
        }
        .with_autonomy_level(transport.mind().autonomy_level())
        .with_kill_switch(transport.mind().kill_switch());
        for tool in brain_env.agent_allowed_tools {
            if tool == "*" {
                policy.allow_all = true;
            } else {
                policy.allowed.insert(tool);
            }
        }
        let executor = Arc::new(yuna_agent::executor::ToolExecutor::new(registry, policy));
        let runtime = yuna_agent::runtime::TaskRuntime::open(&db_path, executor)
            .await
            .map_err(io::Error::other)?;
        let recovered = runtime.recover_on_startup().await.unwrap_or_default();
        tracing::info!(
            recovered_tasks = recovered.len(),
            "native Rust Agent runtime ready"
        );
        transport = transport.with_agent(Arc::new(runtime));
    }
    if let Some(bridge) = hybrid_bridge {
        transport = transport.with_hybrid_bridge(bridge);
    }
    Ok(transport)
}

fn parse_brain_env(default_memory_db: Option<&PathBuf>) -> io::Result<BrainEnv> {
    let enabled = bool_env("YUNA_BRAIN_ENABLED", false)?;
    let mut config = BrainConfig::full_native();
    if let Some(style) = optional_env("YUNA_BRAIN_PRONOUN_STYLE")?
        && !style.trim().is_empty()
    {
        let parsed = parse_style(&style).ok_or_else(|| {
            io::Error::new(
                io::ErrorKind::InvalidInput,
                "YUNA_BRAIN_PRONOUN_STYLE must be one of em_anh, tui_bro, cau_to, minh_ban, sparse",
            )
        })?;
        config.persona.default_style = Some(parsed.to_owned());
    }
    if let Some(val) = optional_env("YUNA_BRAIN_BRAINROT_MAX")? {
        let parsed = val.parse::<f64>().map_err(|_| {
            io::Error::new(
                io::ErrorKind::InvalidInput,
                "invalid YUNA_BRAIN_BRAINROT_MAX",
            )
        })?;
        config.persona.brainrot_ceiling = Some(parsed.clamp(0.0, 1.0));
    }
    if let Some(val) = optional_env("YUNA_BRAIN_HUMOR_MAX")? {
        let parsed = val.parse::<f64>().map_err(|_| {
            io::Error::new(io::ErrorKind::InvalidInput, "invalid YUNA_BRAIN_HUMOR_MAX")
        })?;
        config.persona.humor_ceiling = Some(parsed.clamp(0.0, 1.0));
    }
    config.enable_time = bool_env("YUNA_BRAIN_TIME", true)?;
    if let Some(tz) = optional_env("YUNA_BRAIN_TIMEZONE")? {
        config.timezone_name = tz;
    }
    if let Some(offset) = optional_env("YUNA_BRAIN_UTC_OFFSET_MINUTES")? {
        config.utc_offset_minutes = offset.parse::<i32>().map_err(|_| {
            io::Error::new(
                io::ErrorKind::InvalidInput,
                "invalid YUNA_BRAIN_UTC_OFFSET_MINUTES",
            )
        })?;
    }
    config.validate_replies = bool_env("YUNA_BRAIN_VALIDATE", true)?;
    config.identity_name = optional_env("YUNA_BRAIN_IDENTITY")?.filter(|s| !s.trim().is_empty());
    let initial_mood = optional_env("YUNA_BRAIN_MOOD")?
        .map(|name| parse_mood(&name))
        .unwrap_or(Mood::Neutral);
    let memory_recall = bool_env("YUNA_BRAIN_MEMORY_RECALL", true)?;
    let memory_db = if memory_recall {
        env::var_os("YUNA_BRAIN_MEMORY_DB")
            .map(PathBuf::from)
            .or_else(|| default_memory_db.cloned())
    } else {
        None
    };
    let agent_enabled = bool_env("YUNA_AGENT_ENABLED", false)?;
    let agent_db = env::var_os("YUNA_AGENT_DB").map(PathBuf::from);
    let agent_workspace = env::var_os("YUNA_AGENT_WORKSPACE").map(PathBuf::from);
    let agent_allowed_tools = optional_env("YUNA_AGENT_ALLOWED_TOOLS")?
        .map(|list| {
            list.split(',')
                .map(str::trim)
                .filter(|item| !item.is_empty())
                .map(str::to_owned)
                .collect()
        })
        .unwrap_or_else(|| {
            vec![
                "system_information".into(),
                "memory_search".into(),
                "workspace_list_dir".into(),
                "workspace_read_file".into(),
            ]
        });
    Ok(BrainEnv {
        enabled,
        config,
        initial_mood,
        memory_db,
        agent_enabled,
        agent_db,
        agent_workspace,
        agent_allowed_tools,
    })
}

#[allow(clippy::too_many_arguments)]
async fn serve_acp(
    listener: TcpListener,
    config: AppConfig,
    workspace_dir: PathBuf,
    model_id: String,
    db_path: PathBuf,
    idle_timeout_secs: u64,
    brain_env: BrainEnv,
    hybrid_bridge: Option<ChatBridge>,
) -> Result<(), Box<dyn Error>> {
    let mut acp_cfg = yuna_acp::AgyBridgeConfig::new(&workspace_dir);
    acp_cfg.model_id = Some(model_id);
    acp_cfg.sandbox = true;
    acp_cfg.disable_telemetry = true;

    let acp_provider = Arc::new(
        AgyAcpProvider::open(acp_cfg, &db_path)
            .await
            .map_err(io::Error::other)?,
    );
    let address = listener.local_addr()?;
    let mut transport = Transport::new(config, acp_provider.clone());
    transport = attach_brain_and_bridge(transport, brain_env, None, hybrid_bridge).await?;

    let mind_db = env::var_os("YUNA_MIND_DB")
        .map(PathBuf::from)
        .unwrap_or(db_path);
    if transport.mind().core_blocks_store().await.is_none() {
        transport = transport.with_mind_db(&mind_db).await?;
    }

    let memory = Arc::new(
        yuna_memory::manager::MemoryManager::open(&mind_db)
            .await
            .map_err(io::Error::other)?,
    );
    let tool_router = ConversationManager::default_tool_router(
        transport.mind().autonomy_level(),
        Some(transport.mind().kill_switch()),
    );
    let warudo = Arc::new(tokio::sync::Mutex::new(
        yuna_world::warudo_bridge::WarudoBridge::offline(),
    ));
    let game_summarizer = Arc::new(tokio::sync::Mutex::new(
        yuna_world::game_engine::event_summarizer::GameEventSummarizer::default(),
    ));
    let shared_osu_kill = yuna_world::game_engine::osu_input::KillSwitch::from_shared(
        transport.mind().kill_switch().active_flag(),
    );
    let osu_controller = Arc::new(tokio::sync::Mutex::new(
        yuna_world::game_engine::osu_input::OsuKeyController::with_guard(
            yuna_world::game_engine::osu_input::Win32KeyBackend::new(),
            yuna_world::game_engine::osu_input::OsuInputGuard::new(
                shared_osu_kill,
                yuna_world::game_engine::osu_input::DEFAULT_MAX_FRAME_AGE_MS,
            ),
        ),
    ));
    let voice_engine = Arc::new(tokio::sync::Mutex::new(
        yuna_voice::voice_engine::VoiceEngine::default(),
    ));
    let cm = Arc::new(
        ConversationManager::new(
            memory,
            tool_router,
            warudo,
            game_summarizer,
            osu_controller,
            voice_engine,
        )
        .with_acp_provider(Arc::clone(&acp_provider))
        .with_osu_service(Arc::clone(transport.osu_service())),
    );

    let local_llm = Arc::new(OnDemandLocalLlm::system(LocalLlmConfig {
        idle_timeout_secs,
        ..LocalLlmConfig::default()
    }));
    let _reaper = local_llm.spawn_reaper(transport.shutdown_token());

    transport = transport
        .with_acp_provider(Arc::clone(&acp_provider))
        .with_conversation_manager(cm)
        .with_local_llm(local_llm);
    transport.stage_window().set_port(address.port());

    tracing::info!(
        %address,
        provider = "antigravity-acp",
        workspace = %workspace_dir.display(),
        idle_timeout_secs,
        "chat transport listening in Cloud-First AGY ACP mode"
    );
    transport.serve(listener, stop()).await?;
    let _ = acp_provider.shutdown().await;
    Ok(())
}

#[cfg(feature = "cloud-groq")]
async fn serve_groq(
    listener: TcpListener,
    config: AppConfig,
    model: String,
    prompt: Option<PathBuf>,
    brain_env: BrainEnv,
    hybrid_bridge: Option<ChatBridge>,
) -> Result<(), Box<dyn Error>> {
    use yuna_transport::local_provider::GroqProvider;

    if config.auth_token.is_none() {
        return Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            "Groq requires YUNA_TRANSPORT_TOKEN",
        )
        .into());
    }
    let key = optional_env("GROQ_API_KEY")?
        .ok_or_else(|| io::Error::new(io::ErrorKind::InvalidInput, "Groq requires GROQ_API_KEY"))?;
    let provider = GroqProvider::new(model, &key)?;
    let provider = match prompt {
        Some(path) => provider.with_system_prompt_file(&path)?,
        None => provider,
    };
    let static_system = provider.system_prompt_snapshot();
    let address = listener.local_addr()?;
    let transport = attach_brain_and_bridge(
        Transport::new(config, Arc::new(provider)),
        brain_env,
        static_system,
        hybrid_bridge,
    )
    .await?;
    tracing::info!(%address, provider = "groq", "chat transport listening");
    transport.serve(listener, stop()).await?;
    Ok(())
}

#[cfg(feature = "cloud-gemini")]
#[allow(clippy::too_many_arguments)]
async fn serve_gemini(
    listener: TcpListener,
    config: AppConfig,
    model: String,
    prompt: Option<PathBuf>,
    vision: bool,
    fallback: Option<(u16, String)>,
    brain_env: BrainEnv,
    hybrid_bridge: Option<ChatBridge>,
) -> Result<(), Box<dyn Error>> {
    use yuna_transport::gemini_provider::GeminiProvider;

    let token = config.auth_token.as_ref().ok_or_else(|| {
        io::Error::new(
            io::ErrorKind::InvalidInput,
            "Gemini requires YUNA_TRANSPORT_TOKEN",
        )
    })?;
    let key = optional_env("GEMINI_API_KEY")?.ok_or_else(|| {
        io::Error::new(
            io::ErrorKind::InvalidInput,
            "Gemini requires GEMINI_API_KEY",
        )
    })?;
    if *token == key {
        return Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            "configure a transport token distinct from the Gemini API key",
        )
        .into());
    }
    let provider = GeminiProvider::new(model, &key)?.with_vision(vision);
    let provider = match prompt.as_deref() {
        Some(path) => provider.with_system_prompt_file(path)?,
        None => provider,
    };
    let static_system = provider.system_prompt_snapshot();
    let address = listener.local_addr()?;
    let fallback = if let Some((port, fallback_model)) = fallback {
        if port == address.port() {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "transport and fallback ports must differ",
            )
            .into());
        }
        Some(provider.local_fallback(port, fallback_model)?)
    } else {
        None
    };
    let mut transport = Transport::new(config, Arc::new(provider));
    if let Some(fallback) = fallback {
        transport = transport.with_fallback(Arc::new(fallback));
    }
    let transport =
        attach_brain_and_bridge(transport, brain_env, static_system, hybrid_bridge).await?;
    tracing::info!(%address, provider = "gemini", "chat transport listening");
    transport.serve(listener, stop()).await?;
    Ok(())
}

fn bool_env(name: &str, default: bool) -> io::Result<bool> {
    match optional_env(name)?.as_deref() {
        None => Ok(default),
        Some("0") => Ok(false),
        Some("1") => Ok(true),
        _ => Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            format!("{name} must be 0 or 1"),
        )),
    }
}

fn gemini_option(name: &str, gemini_enabled: bool) -> io::Result<bool> {
    match optional_env(name)?.as_deref() {
        None | Some("0") => Ok(false),
        Some("1") if gemini_enabled => Ok(true),
        _ => Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            format!("{name} requires Gemini mode and a value of 0 or 1"),
        )),
    }
}

fn bridge_option(name: &str, bridge_enabled: bool) -> io::Result<bool> {
    match optional_env(name)?.as_deref() {
        None | Some("0") => Ok(false),
        Some("1") if bridge_enabled => Ok(true),
        _ => Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            format!("{name} requires bridge mode and a value of 0 or 1"),
        )),
    }
}

fn optional_env(name: &str) -> io::Result<Option<String>> {
    match env::var(name) {
        Ok(value) => Ok(Some(value)),
        Err(env::VarError::NotPresent) => Ok(None),
        Err(_) => Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            format!("invalid {name} encoding"),
        )),
    }
}

async fn stop() {
    if let Err(error) = tokio::signal::ctrl_c().await {
        tracing::warn!(kind = ?error.kind(), "shutdown signal unavailable");
    }
}
