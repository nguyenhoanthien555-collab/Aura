use std::{env, error::Error, io, net::Ipv4Addr, sync::Arc};

use tokio::net::TcpListener;
use yuna_transport::{AppConfig, Transport, fixture::FixtureProvider};

#[tokio::main]
async fn main() -> Result<(), Box<dyn Error>> {
    tracing_subscriber::fmt().with_target(false).try_init().ok();
    let port = match env::var("YUNA_TRANSPORT_PORT") {
        Ok(value) => value.parse::<u16>()?,
        Err(env::VarError::NotPresent) => 8012,
        Err(error) => return Err(error.into()),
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
        ..AppConfig::default()
    };
    let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, port)).await?;
    tracing::info!(address = %listener.local_addr()?, provider = "fixture", "chat transport listening");
    Transport::new(config, Arc::new(FixtureProvider))
        .serve(listener, async {
            if let Err(error) = tokio::signal::ctrl_c().await {
                tracing::warn!(kind = ?error.kind(), "shutdown signal unavailable");
            }
        })
        .await?;
    Ok(())
}
