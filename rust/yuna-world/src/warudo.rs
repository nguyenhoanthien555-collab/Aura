use std::fmt::Write as _;
use std::io;
use std::net::{Ipv4Addr, UdpSocket};
use std::time::{Duration, Instant};

use thiserror::Error;

pub const DEFAULT_IFACIAL_PORT: u16 = 49_983;
pub const FRAME_INTERVAL: Duration = Duration::from_millis(20);
const REFRESH_INTERVAL: Duration = Duration::from_millis(250);

const CHANNELS: &[&str] = &[
    "eyeBlink_L",
    "eyeBlink_R",
    "eyeLookDown_L",
    "eyeLookDown_R",
    "eyeLookIn_L",
    "eyeLookIn_R",
    "eyeLookOut_L",
    "eyeLookOut_R",
    "eyeLookUp_L",
    "eyeLookUp_R",
    "eyeSquint_L",
    "eyeSquint_R",
    "eyeWide_L",
    "eyeWide_R",
    "jawForward",
    "jawLeft",
    "jawRight",
    "jawOpen",
    "mouthClose",
    "mouthFunnel",
    "mouthPucker",
    "mouthLeft",
    "mouthRight",
    "mouthSmile_L",
    "mouthSmile_R",
    "mouthFrown_L",
    "mouthFrown_R",
    "mouthDimple_L",
    "mouthDimple_R",
    "mouthStretch_L",
    "mouthStretch_R",
    "mouthRollLower",
    "mouthRollUpper",
    "mouthShrugLower",
    "mouthShrugUpper",
    "mouthPress_L",
    "mouthPress_R",
    "mouthLowerDown_L",
    "mouthLowerDown_R",
    "mouthUpperUp_L",
    "mouthUpperUp_R",
    "browDown_L",
    "browDown_R",
    "browInnerUp",
    "browOuterUp_L",
    "browOuterUp_R",
    "cheekPuff",
    "cheekSquint_L",
    "cheekSquint_R",
    "noseSneer_L",
    "noseSneer_R",
    "tongueOut",
];

#[derive(Debug, Error)]
pub enum WarudoError {
    #[error("mouth amplitude must be finite")]
    InvalidAmount,
    #[error("unable to send the local Warudo frame")]
    Socket(#[from] io::Error),
}

pub fn mouth_packet(amount: f64) -> Result<String, WarudoError> {
    Ok(encode(mouth_percent(amount)?))
}

fn mouth_percent(amount: f64) -> Result<u8, WarudoError> {
    if !amount.is_finite() {
        return Err(WarudoError::InvalidAmount);
    }
    Ok((amount.clamp(0.0, 1.0) * 100.0).round_ties_even() as u8)
}

fn encode(percent: u8) -> String {
    let mut packet = String::with_capacity(1024);
    for channel in CHANNELS {
        let value = if *channel == "jawOpen" { percent } else { 0 };
        write!(&mut packet, "{channel}-{value}|").expect("writing to a string is infallible");
    }
    packet.push_str("=head#0,0,0,0,0,0|rightEye#0,0,0|leftEye#0,0,0|");
    packet
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct MouthTurn(u64);

/// Runs on the owning world event loop. At most one pending mouth level and
/// one active turn are retained, regardless of callback rate.
pub struct WarudoMouth {
    socket: UdpSocket,
    generation: u64,
    active: Option<MouthTurn>,
    last_sequence: Option<u64>,
    pending: Option<u8>,
    last_sent: Option<(Instant, u8)>,
}

impl WarudoMouth {
    /// Destination is restricted to IPv4 loopback for the local render scene.
    pub fn connect(port: u16) -> Result<Self, WarudoError> {
        let socket = UdpSocket::bind((Ipv4Addr::LOCALHOST, 0))?;
        socket.connect((Ipv4Addr::LOCALHOST, port))?;
        socket.set_nonblocking(true)?;
        Ok(Self {
            socket,
            generation: 0,
            active: None,
            last_sequence: None,
            pending: Some(0),
            last_sent: None,
        })
    }

    pub fn begin(&mut self) -> MouthTurn {
        self.generation += 1;
        let turn = MouthTurn(self.generation);
        self.active = Some(turn);
        self.last_sequence = None;
        self.pending = Some(0);
        turn
    }

    /// Coalesce levels while keeping strictly increasing frame sequences
    /// within the current turn. Returns false for stale input.
    pub fn submit(
        &mut self,
        turn: MouthTurn,
        sequence: u64,
        amount: f64,
    ) -> Result<bool, WarudoError> {
        if self.active != Some(turn) || self.last_sequence.is_some_and(|last| sequence <= last) {
            return Ok(false);
        }
        self.pending = Some(mouth_percent(amount)?);
        self.last_sequence = Some(sequence);
        Ok(true)
    }

    pub fn end(&mut self, turn: MouthTurn) -> bool {
        if self.active != Some(turn) {
            return false;
        }
        self.active = None;
        self.pending = Some(0);
        true
    }

    /// Send changed levels at up to 50 Hz and refresh the last level after
    /// 250 ms so a newly opened receiver can converge.
    pub fn tick(&mut self, now: Instant) -> Result<bool, WarudoError> {
        let mut level = self.pending.unwrap_or(0);
        if let Some((sent_at, previous)) = self.last_sent {
            level = self.pending.unwrap_or(previous);
            let elapsed = now.saturating_duration_since(sent_at);
            let interval = if previous == level {
                REFRESH_INTERVAL
            } else {
                FRAME_INTERVAL
            };
            if elapsed < interval {
                return Ok(false);
            }
        }
        let packet = encode(level);
        let sent = self.socket.send(packet.as_bytes());
        match sent {
            Ok(bytes) if bytes == packet.len() => {
                self.last_sent = Some((now, level));
                self.pending = None;
                Ok(true)
            }
            Ok(_) => Err(io::Error::new(io::ErrorKind::WriteZero, "truncated datagram").into()),
            Err(error) if error.kind() == io::ErrorKind::WouldBlock => Ok(false),
            Err(error) => Err(error.into()),
        }
    }
}
