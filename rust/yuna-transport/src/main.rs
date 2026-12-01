use std::{env, error::Error, io, net::Ipv4Addr, path::PathBuf, sync::Arc, time::Duration};

use tokio::net::TcpListener;
use yuna_transport::{
    AppConfig, Provider, Transport, bridge::ChatBridge, fixture::FixtureProvider,
    local_provider::LocalProvider,
};

type SharedProvider = Arc<dyn Provider>;

#[tokio::main]
async fn main() -> Result<(), Box<dyn Error>> {
    tracing_subscriber::fmt().with_target(false).try_init().ok();
    let port = match env::var("YUNA_TRANSPORT_PORT") {
        Ok(value) => value.parse::<u16>()?,
        Err(env::VarError::NotPresent) => 8012,
        Err(error) => return Err(error.into()),
    };
    let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, port)).await?;
    let address = listener.local_addr()?;
    let bridge_port = optional_env("YUNA_TRANSPORT_UPSTREAM_PORT")?;
    let bridge_android_reads =
        bridge_option("YUNA_TRANSPORT_ANDROID_READS", bridge_port.is_some())?;
    let bridge_android_notifications = bridge_option(
        "YUNA_TRANSPORT_ANDROID_NOTIFICATIONS",
        bridge_port.is_some(),
    )?;
    let bridge_android_sync_writes =
        bridge_option("YUNA_TRANSPORT_ANDROID_SYNC_WRITES", bridge_port.is_some())?;
    let bridge_android_memory_writes = bridge_option(
        "YUNA_TRANSPORT_ANDROID_MEMORY_WRITES",
        bridge_port.is_some(),
    )?;
    let bridge_android_settings_writes = bridge_option(
        "YUNA_TRANSPORT_ANDROID_SETTINGS_WRITES",
        bridge_port.is_some(),
    )?;
    let bridge_android_screen =
        bridge_option("YUNA_TRANSPORT_ANDROID_SCREEN", bridge_port.is_some())?;
    let bridge_android_device =
        bridge_option("YUNA_TRANSPORT_ANDROID_DEVICE", bridge_port.is_some())?;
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
    let persona = match optional_env("YUNA_LOCAL_PROVIDER_PERSONA")?.as_deref() {
        None | Some("0") => false,
        Some("1") => true,
        _ => {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "YUNA_LOCAL_PROVIDER_PERSONA must be 0 or 1",
            )
            .into());
        }
    };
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
    let vision = match optional_env("YUNA_LOCAL_PROVIDER_VISION")?.as_deref() {
        None | Some("0") => false,
        Some("1") => true,
        _ => {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "YUNA_LOCAL_PROVIDER_VISION must be 0 or 1",
            )
            .into());
        }
    };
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
    let retain_history = match optional_env("YUNA_LOCAL_PROVIDER_HISTORY")?.as_deref() {
        None | Some("0") => false,
        Some("1") => true,
        _ => {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "YUNA_LOCAL_PROVIDER_HISTORY must be 0 or 1",
            )
            .into());
        }
    };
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
    let modes = [
        bridge_port.is_some(),
        local_options,
        groq_model.is_some(),
        gemini_model.is_some(),
    ];
    if modes.into_iter().filter(|enabled| *enabled).count() > 1 {
        return Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            "select one of FastAPI bridge, local inference, Groq, or Gemini",
        )
        .into());
    }
    if let Some(value) = bridge_port {
        let bridge = ChatBridge::new(value.parse::<u16>()?)?;
        let bridge = if bridge_android_reads {
            bridge.with_android_reads()
        } else {
            bridge
        };
        let bridge = if bridge_android_notifications {
            bridge.with_android_notifications()
        } else {
            bridge
        };
        let bridge = if bridge_android_sync_writes {
            bridge.with_android_sync_writes()
        } else {
            bridge
        };
        let bridge = if bridge_android_memory_writes {
            bridge.with_android_memory_writes()
        } else {
            bridge
        };
        let bridge = if bridge_android_settings_writes {
            bridge.with_android_settings_writes()
        } else {
            bridge
        };
        let bridge = if bridge_android_screen {
            bridge.with_android_screen()
        } else {
            bridge
        };
        let bridge = if bridge_android_device {
            bridge.with_android_device()
        } else {
            bridge
        };
        tracing::info!(%address, mode = "fastapi", "chat transport listening");
        bridge.serve(listener, stop()).await?;
        return Ok(());
    }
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
    if let Some(model) = gemini_model {
        #[cfg(feature = "cloud-gemini")]
        return serve_gemini(
            listener,
            config,
            model,
            gemini_prompt,
            gemini_vision,
            gemini_fallback,
        )
        .await;
        #[cfg(not(feature = "cloud-gemini"))]
        {
            let _ = (model, gemini_vision, gemini_fallback);
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "Gemini requires the cloud-gemini build feature",
            )
            .into());
        }
    }
    if let Some(model) = groq_model {
        #[cfg(feature = "cloud-groq")]
        return serve_groq(listener, config, model, groq_prompt).await;
        #[cfg(not(feature = "cloud-groq"))]
        {
            let _ = model;
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "Groq requires the cloud-groq build feature",
            )
            .into());
        }
    }
    let (provider, fallback): (SharedProvider, Option<SharedProvider>) = match (model_port, model) {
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
            (Arc::new(FixtureProvider), None)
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
            let provider = LocalProvider::new(provider_port, model)?
                .with_persona(persona)
                .with_vision(vision)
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
            (Arc::new(provider), fallback)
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
    tracing::info!(%address, provider = provider_id, "chat transport listening");
    transport.serve(listener, stop()).await?;
    Ok(())
}

#[cfg(feature = "cloud-groq")]
async fn serve_groq(
    listener: TcpListener,
    config: AppConfig,
    model: String,
    prompt: Option<PathBuf>,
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
    let address = listener.local_addr()?;
    tracing::info!(%address, provider = "groq", "chat transport listening");
    Transport::new(config, Arc::new(provider))
        .serve(listener, stop())
        .await?;
    Ok(())
}

#[cfg(feature = "cloud-gemini")]
async fn serve_gemini(
    listener: TcpListener,
    config: AppConfig,
    model: String,
    prompt: Option<PathBuf>,
    vision: bool,
    fallback: Option<(u16, String)>,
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
    tracing::info!(%address, provider = "gemini", "chat transport listening");
    transport.serve(listener, stop()).await?;
    Ok(())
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
