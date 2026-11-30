use std::collections::{BTreeMap, BTreeSet};
use std::io;
use std::net::UdpSocket;
use std::time::{Duration, Instant};

use rosc::{OscBundle, OscMessage, OscPacket, OscType, encoder};
use thiserror::Error;

use crate::local_udp;

pub const DEFAULT_VMC_PORT: u16 = 39_539;
const UPDATE_INTERVAL: Duration = Duration::from_millis(25);
const REFRESH_INTERVAL: Duration = Duration::from_millis(250);

#[derive(Debug, Error)]
pub enum ExpressionError {
    #[error("invalid expression mapping")]
    Mapping,
    #[error("invalid expression intensity")]
    Intensity,
    #[error("unable to encode expression packet")]
    Encode(#[from] rosc::OscError),
    #[error("unable to send local expression packet")]
    Socket(#[from] io::Error),
}

/// The application owns expression policy. This adapter maps its selected
/// expression to the model's case-sensitive VMC blendshape names.
pub struct VmcExpressions {
    socket: UdpSocket,
    mapping: BTreeMap<String, String>,
    names: BTreeSet<String>,
    selected: Option<(String, f32)>,
    newest_revision: Option<u64>,
    last_sent: Option<Instant>,
    dirty: bool,
}

impl VmcExpressions {
    pub fn connect(port: u16, mapping: BTreeMap<String, String>) -> Result<Self, ExpressionError> {
        let valid_name =
            |name: &str| !name.trim().is_empty() && name.len() <= 64 && !name.contains('\0');
        if port == 0
            || mapping.is_empty()
            || mapping.len() > 16
            || mapping
                .iter()
                .any(|(expression, model)| !valid_name(expression) || !valid_name(model))
        {
            return Err(ExpressionError::Mapping);
        }
        let names = mapping.values().cloned().collect();
        Ok(Self {
            socket: local_udp::connect(port)?,
            mapping,
            names,
            selected: None,
            newest_revision: None,
            last_sent: None,
            dirty: true,
        })
    }

    /// Coalesce newer state revisions. A missing or unmapped expression
    /// resets only the blendshapes this adapter was configured to own.
    pub fn submit(
        &mut self,
        revision: u64,
        expression: Option<&str>,
        weight: f32,
    ) -> Result<bool, ExpressionError> {
        if self
            .newest_revision
            .is_some_and(|previous| revision <= previous)
        {
            return Ok(false);
        }
        if !weight.is_finite() || !(0.0..=1.0).contains(&weight) {
            return Err(ExpressionError::Intensity);
        }
        let selection = expression
            .and_then(|expression| self.mapping.get(expression))
            .filter(|_| weight > 0.0)
            .map(|name| (name.clone(), weight));
        self.newest_revision = Some(revision);
        if selection != self.selected {
            self.dirty = true;
            self.selected = selection;
        }
        Ok(true)
    }

    pub fn tick(&mut self, now: Instant) -> Result<bool, ExpressionError> {
        let interval = if self.dirty {
            UPDATE_INTERVAL
        } else {
            REFRESH_INTERVAL
        };
        if self
            .last_sent
            .is_some_and(|last| now.saturating_duration_since(last) < interval)
        {
            return Ok(false);
        }
        let packet = self.packet()?;
        if !local_udp::send(&self.socket, &packet)? {
            return Ok(false);
        }
        self.last_sent = Some(now);
        self.dirty = false;
        Ok(true)
    }

    /// Send a neutral frame immediately during renderer shutdown.
    pub fn clear(&mut self) -> Result<bool, ExpressionError> {
        self.selected = None;
        self.dirty = true;
        self.last_sent = None;
        self.tick(Instant::now())
    }

    fn packet(&self) -> Result<Vec<u8>, rosc::OscError> {
        let mut content: Vec<_> = self
            .names
            .iter()
            .map(|name| {
                let weight = self
                    .selected
                    .as_ref()
                    .filter(|(selected, _)| name == selected)
                    .map_or(0.0, |(_, weight)| *weight);
                message(
                    "/VMC/Ext/Blend/Val",
                    vec![OscType::String(name.clone()), OscType::Float(weight)],
                )
            })
            .collect();
        content.push(message("/VMC/Ext/Blend/Apply", vec![]));
        encoder::encode(&OscPacket::Bundle(OscBundle {
            timetag: (0, 1).into(),
            content,
        }))
    }
}

fn message(address: &str, args: Vec<OscType>) -> OscPacket {
    OscPacket::Message(OscMessage {
        addr: address.into(),
        args,
    })
}
