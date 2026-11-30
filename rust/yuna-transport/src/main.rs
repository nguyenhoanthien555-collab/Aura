use std::{env, error::Error, io, net::Ipv4Addr, sync::Arc};

use tokio::net::TcpListener;
use yuna_transport::{AppConfig, Transport, bridge::ChatBridge, fixture::FixtureProvider};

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
    match env::var("YUNA_TRANSPORT_UPSTREAM_PORT") {
        Ok(value) => {
            let bridge = ChatBridge::new(value.parse::<u16>()?)?;
            tracing::info!(%address, mode = "fastapi", "chat transport listening");
            bridge.serve(listener, stop()).await?;
            return Ok(());
        }
        Err(env::VarError::NotPresent) => {}
        Err(_) => {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "invalid upstream port encoding",
            )
            .into());
        }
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
        ..AppConfig::default()
    };
    tracing::info!(%address, provider = "fixture", "chat transport listening");
    Transport::new(config, Arc::new(FixtureProvider))
        .serve(listener, stop())
        .await?;
    Ok(())
}

async fn stop() {
    if let Err(error) = tokio::signal::ctrl_c().await {
        tracing::warn!(kind = ?error.kind(), "shutdown signal unavailable");
    }
}
