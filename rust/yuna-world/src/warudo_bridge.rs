use std::{
    collections::BTreeMap,
    io,
    net::UdpSocket,
    time::Instant,
};

use rosc::{OscMessage, OscPacket, OscType, encoder};
use serde::{Deserialize, Serialize};
use thiserror::Error;

use crate::{
    local_udp,
    scene::{AvatarActivity, SceneError, WarudoSceneController, default_vrm_mood_mapping},
    warudo::MouthTurn,
};

pub const MAX_ANIMATION_NAME_LEN: usize = 64;

/// Supported Warudo expression presets for Yuna.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum ExpressionPreset {
    Happy,
    Curious,
    Focused,
    Teasing,
    Sleepy,
    #[default]
    Neutral,
    Surprised,
    Blush,
}

impl ExpressionPreset {
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::Happy => "happy",
            Self::Curious => "curious",
            Self::Focused => "focused",
            Self::Teasing => "teasing",
            Self::Sleepy => "sleepy",
            Self::Neutral => "neutral",
            Self::Surprised => "surprised",
            Self::Blush => "blush",
        }
    }

    pub fn parse(raw: &str) -> Option<Self> {
        match raw.trim().to_ascii_lowercase().as_str() {
            "happy" => Some(Self::Happy),
            "curious" => Some(Self::Curious),
            "focused" => Some(Self::Focused),
            "teasing" => Some(Self::Teasing),
            "sleepy" => Some(Self::Sleepy),
            "neutral" => Some(Self::Neutral),
            "surprised" => Some(Self::Surprised),
            "blush" => Some(Self::Blush),
            _ => None,
        }
    }
}

/// Complete VRM blendshape mapping covering all non-neutral Yuna expression presets.
pub fn bridge_vrm_mood_mapping() -> BTreeMap<String, String> {
    let mut mapping = default_vrm_mood_mapping();
    mapping.insert("surprised".into(), "Surprised".into());
    mapping.insert("blush".into(), "Blush".into());
    mapping
}

#[derive(Debug, Error)]
pub enum WarudoBridgeError {
    #[error("unknown expression preset `{0}`")]
    UnknownPreset(String),
    #[error("expression intensity must be finite")]
    InvalidIntensity,
    #[error("invalid animation command name `{0}`")]
    InvalidAnimation(String),
    #[error("scene controller error: {0}")]
    Scene(#[from] SceneError),
    #[error("socket error: {0}")]
    Socket(#[from] io::Error),
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct WarudoStateSnapshot {
    pub connected: bool,
    pub vmc_port: Option<u16>,
    pub mouth_port: Option<u16>,
    pub expression: ExpressionPreset,
    pub intensity: f32,
    pub activity: String,
    pub last_animation: Option<String>,
    pub animation_triggers: u64,
    pub mouth_level: f64,
    pub packets_attempted: u64,
    pub packets_sent: u64,
    pub offline_events: u64,
    pub last_error: Option<String>,
}

/// Offline-safe wrapper around [`WarudoSceneController`] providing validated
/// expression presets, animation triggers, intensity clamping, and state snapshots.
pub struct WarudoBridge {
    controller: Option<WarudoSceneController>,
    anim_socket: Option<UdpSocket>,
    vmc_port: Option<u16>,
    mouth_port: Option<u16>,
    expression: ExpressionPreset,
    intensity: f32,
    activity: AvatarActivity,
    last_animation: Option<String>,
    animation_triggers: u64,
    mouth_level: f64,
    active_turn: Option<MouthTurn>,
    packets_attempted: u64,
    packets_sent: u64,
    offline_events: u64,
    last_error: Option<String>,
}

impl Default for WarudoBridge {
    fn default() -> Self {
        Self::offline()
    }
}

impl WarudoBridge {
    /// Create an offline-safe bridge that tracks state without opening UDP sockets.
    pub fn offline() -> Self {
        Self {
            controller: None,
            anim_socket: None,
            vmc_port: None,
            mouth_port: None,
            expression: ExpressionPreset::Neutral,
            intensity: 0.0,
            activity: AvatarActivity::Idle,
            last_animation: None,
            animation_triggers: 0,
            mouth_level: 0.0,
            active_turn: None,
            packets_attempted: 0,
            packets_sent: 0,
            offline_events: 0,
            last_error: None,
        }
    }

    /// Connect to loopback VMC and iFacialMocap UDP ports, gracefully falling back
    /// to offline state recording if the receiver is not currently bound.
    pub fn connect(vmc_port: u16, mouth_port: u16) -> Result<Self, WarudoBridgeError> {
        let controller =
            WarudoSceneController::connect(vmc_port, mouth_port, bridge_vrm_mood_mapping())?;
        let anim_socket = local_udp::connect(vmc_port)?;
        Ok(Self {
            controller: Some(controller),
            anim_socket: Some(anim_socket),
            vmc_port: Some(vmc_port),
            mouth_port: Some(mouth_port),
            expression: ExpressionPreset::Neutral,
            intensity: 0.0,
            activity: AvatarActivity::Idle,
            last_animation: None,
            animation_triggers: 0,
            mouth_level: 0.0,
            active_turn: None,
            packets_attempted: 0,
            packets_sent: 0,
            offline_events: 0,
            last_error: None,
        })
    }

    /// Connect if ports are valid, otherwise fall back to offline mode instead of failing.
    pub fn connect_or_offline(vmc_port: u16, mouth_port: u16) -> Self {
        match Self::connect(vmc_port, mouth_port) {
            Ok(bridge) => bridge,
            Err(err) => {
                let mut bridge = Self::offline();
                bridge.last_error = Some(err.to_string());
                bridge
            }
        }
    }

    pub fn snapshot(&self) -> WarudoStateSnapshot {
        WarudoStateSnapshot {
            connected: self.controller.is_some(),
            vmc_port: self.vmc_port,
            mouth_port: self.mouth_port,
            expression: self.expression,
            intensity: self.intensity,
            activity: activity_name(self.activity).to_owned(),
            last_animation: self.last_animation.clone(),
            animation_triggers: self.animation_triggers,
            mouth_level: self.mouth_level,
            packets_attempted: self.packets_attempted,
            packets_sent: self.packets_sent,
            offline_events: self.offline_events,
            last_error: self.last_error.clone(),
        }
    }

    pub fn set_expression(
        &mut self,
        preset: &str,
        intensity: f32,
    ) -> Result<WarudoStateSnapshot, WarudoBridgeError> {
        self.set_expression_at(preset, intensity, Instant::now())
    }

    pub fn set_expression_at(
        &mut self,
        preset: &str,
        intensity: f32,
        now: Instant,
    ) -> Result<WarudoStateSnapshot, WarudoBridgeError> {
        let parsed = ExpressionPreset::parse(preset)
            .ok_or_else(|| WarudoBridgeError::UnknownPreset(preset.to_owned()))?;
        if !intensity.is_finite() {
            return Err(WarudoBridgeError::InvalidIntensity);
        }
        let clamped = if parsed == ExpressionPreset::Neutral {
            0.0
        } else {
            intensity.clamp(0.0, 1.0)
        };

        self.expression = parsed;
        self.intensity = clamped;

        if let Some(ctrl) = self.controller.as_mut() {
            self.packets_attempted += 1;
            match ctrl.set_mood(parsed.as_str(), clamped, now) {
                Ok(()) => {
                    self.packets_sent += 1;
                    self.last_error = None;
                }
                Err(err) if is_offline_scene_err(&err) => {
                    self.offline_events += 1;
                    self.last_error = Some(err.to_string());
                }
                Err(err) => return Err(err.into()),
            }
        } else {
            self.offline_events += 1;
        }

        Ok(self.snapshot())
    }

    pub fn trigger_animation(
        &mut self,
        animation: &str,
    ) -> Result<WarudoStateSnapshot, WarudoBridgeError> {
        let trimmed = animation.trim();
        if trimmed.is_empty()
            || trimmed.len() > MAX_ANIMATION_NAME_LEN
            || trimmed.contains('\0')
        {
            return Err(WarudoBridgeError::InvalidAnimation(animation.to_owned()));
        }

        self.last_animation = Some(trimmed.to_owned());
        self.animation_triggers += 1;

        if let Some(socket) = self.anim_socket.as_ref() {
            let packet = encode_animation_osc(trimmed)
                .map_err(|e| WarudoBridgeError::InvalidAnimation(e.to_string()))?;
            self.packets_attempted += 1;
            match local_udp::send(socket, &packet) {
                Ok(true) => {
                    self.packets_sent += 1;
                    self.last_error = None;
                }
                Ok(false) => {
                    self.offline_events += 1;
                }
                Err(err) if is_offline_io_err(&err) => {
                    self.offline_events += 1;
                    self.last_error = Some(err.to_string());
                }
                Err(err) => return Err(err.into()),
            }
        } else {
            self.offline_events += 1;
        }

        Ok(self.snapshot())
    }

    pub fn set_activity(&mut self, activity: AvatarActivity) -> WarudoStateSnapshot {
        self.activity = activity;
        if let Some(ctrl) = self.controller.as_mut() {
            ctrl.set_activity(activity);
        }
        self.snapshot()
    }

    pub fn begin_speech(&mut self) -> Result<Option<MouthTurn>, WarudoBridgeError> {
        self.begin_speech_at(Instant::now())
    }

    pub fn begin_speech_at(&mut self, now: Instant) -> Result<Option<MouthTurn>, WarudoBridgeError> {
        self.activity = AvatarActivity::Speaking;
        self.mouth_level = 0.0;
        if let Some(ctrl) = self.controller.as_mut() {
            self.packets_attempted += 1;
            match ctrl.begin_speech_turn(now) {
                Ok(turn) => {
                    self.active_turn = Some(turn);
                    self.packets_sent += 1;
                    self.last_error = None;
                    Ok(Some(turn))
                }
                Err(err) if is_offline_scene_err(&err) => {
                    self.offline_events += 1;
                    self.last_error = Some(err.to_string());
                    Ok(None)
                }
                Err(err) => Err(err.into()),
            }
        } else {
            self.offline_events += 1;
            Ok(None)
        }
    }

    pub fn push_mouth(
        &mut self,
        amplitude: f64,
        now: Instant,
    ) -> Result<bool, WarudoBridgeError> {
        if !amplitude.is_finite() {
            return Err(WarudoBridgeError::InvalidIntensity);
        }
        let clamped = amplitude.clamp(0.0, 1.0);
        self.mouth_level = clamped;

        if let (Some(ctrl), Some(turn)) = (self.controller.as_mut(), self.active_turn) {
            self.packets_attempted += 1;
            match ctrl.push_mouth_amplitude(turn, clamped, now) {
                Ok(sent) => {
                    if sent {
                        self.packets_sent += 1;
                    }
                    self.last_error = None;
                    Ok(sent)
                }
                Err(err) if is_offline_scene_err(&err) => {
                    self.offline_events += 1;
                    self.last_error = Some(err.to_string());
                    Ok(false)
                }
                Err(err) => Err(err.into()),
            }
        } else {
            self.offline_events += 1;
            Ok(false)
        }
    }

    pub fn end_speech(&mut self) -> Result<WarudoStateSnapshot, WarudoBridgeError> {
        self.end_speech_at(Instant::now())
    }

    pub fn end_speech_at(&mut self, now: Instant) -> Result<WarudoStateSnapshot, WarudoBridgeError> {
        self.activity = AvatarActivity::Idle;
        self.mouth_level = 0.0;
        if let (Some(ctrl), Some(turn)) = (self.controller.as_mut(), self.active_turn.take()) {
            self.packets_attempted += 1;
            match ctrl.end_speech_turn(turn, now) {
                Ok(()) => {
                    self.packets_sent += 1;
                    self.last_error = None;
                }
                Err(err) if is_offline_scene_err(&err) => {
                    self.offline_events += 1;
                    self.last_error = Some(err.to_string());
                }
                Err(err) => return Err(err.into()),
            }
        } else {
            self.offline_events += 1;
        }
        Ok(self.snapshot())
    }

    pub fn reset(&mut self) -> Result<WarudoStateSnapshot, WarudoBridgeError> {
        self.reset_at(Instant::now())
    }

    pub fn reset_at(&mut self, now: Instant) -> Result<WarudoStateSnapshot, WarudoBridgeError> {
        self.expression = ExpressionPreset::Neutral;
        self.intensity = 0.0;
        self.activity = AvatarActivity::Idle;
        self.mouth_level = 0.0;
        self.active_turn = None;

        if let Some(ctrl) = self.controller.as_mut() {
            self.packets_attempted += 1;
            match ctrl.reset_neutral(now) {
                Ok(()) => {
                    self.packets_sent += 1;
                    self.last_error = None;
                }
                Err(err) if is_offline_scene_err(&err) => {
                    self.offline_events += 1;
                    self.last_error = Some(err.to_string());
                }
                Err(err) => return Err(err.into()),
            }
        } else {
            self.offline_events += 1;
        }
        Ok(self.snapshot())
    }
}

fn encode_animation_osc(name: &str) -> Result<Vec<u8>, rosc::OscError> {
    encoder::encode(&OscPacket::Message(OscMessage {
        addr: "/VMC/Ext/Anim/Trigger".into(),
        args: vec![OscType::String(name.to_owned()), OscType::Int(1)],
    }))
}

fn activity_name(activity: AvatarActivity) -> &'static str {
    match activity {
        AvatarActivity::Idle => "idle",
        AvatarActivity::Listening => "listening",
        AvatarActivity::Thinking => "thinking",
        AvatarActivity::Speaking => "speaking",
    }
}

fn is_offline_io_err(err: &io::Error) -> bool {
    matches!(
        err.kind(),
        io::ErrorKind::ConnectionReset
            | io::ErrorKind::ConnectionRefused
            | io::ErrorKind::NotConnected
            | io::ErrorKind::WouldBlock
    )
}

fn is_offline_scene_err(err: &SceneError) -> bool {
    match err {
        SceneError::Expression(crate::vmc::ExpressionError::Socket(io_err)) => {
            is_offline_io_err(io_err)
        }
        SceneError::Mouth(crate::warudo::WarudoError::Socket(io_err)) => {
            is_offline_io_err(io_err)
        }
        _ => false,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::net::Ipv4Addr;
    use std::time::Duration;

    #[test]
    fn offline_safe_bridge_records_presets_clamps_intensity_and_triggers_animations() {
        let mut bridge = WarudoBridge::offline();
        assert!(!bridge.snapshot().connected);

        let snap = bridge.set_expression("HAPPY", 1.75).unwrap();
        assert_eq!(snap.expression, ExpressionPreset::Happy);
        assert_eq!(snap.intensity, 1.0);
        assert_eq!(snap.offline_events, 1);

        let blush = bridge.set_expression("blush", -0.4).unwrap();
        assert_eq!(blush.expression, ExpressionPreset::Blush);
        assert_eq!(blush.intensity, 0.0);

        let anim = bridge.trigger_animation("wave_hello").unwrap();
        assert_eq!(anim.last_animation.as_deref(), Some("wave_hello"));
        assert_eq!(anim.animation_triggers, 1);

        assert!(matches!(
            bridge.set_expression("unknown_mood", 0.5),
            Err(WarudoBridgeError::UnknownPreset(_))
        ));
        assert!(matches!(
            bridge.set_expression("happy", f32::NAN),
            Err(WarudoBridgeError::InvalidIntensity)
        ));

        let reset = bridge.reset().unwrap();
        assert_eq!(reset.expression, ExpressionPreset::Neutral);
        assert_eq!(reset.intensity, 0.0);
        assert_eq!(reset.activity, "idle");
    }

    #[test]
    fn connected_bridge_sends_real_vmc_animation_and_ifacialmocap_packets_on_loopback() {
        let vmc_rx = UdpSocket::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
        vmc_rx
            .set_read_timeout(Some(Duration::from_millis(500)))
            .unwrap();
        let mouth_rx = UdpSocket::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
        mouth_rx
            .set_read_timeout(Some(Duration::from_millis(500)))
            .unwrap();

        let vmc_port = vmc_rx.local_addr().unwrap().port();
        let mouth_port = mouth_rx.local_addr().unwrap().port();
        let mut bridge = WarudoBridge::connect(vmc_port, mouth_port).unwrap();

        let t0 = Instant::now();
        let snap = bridge.set_expression_at("teasing", 0.72, t0).unwrap();
        assert!(snap.connected);
        assert_eq!(snap.expression, ExpressionPreset::Teasing);
        assert!((snap.intensity - 0.72).abs() < 1e-6);

        let mut buf = [0u8; 2048];
        let vmc_len = vmc_rx.recv(&mut buf).unwrap();
        let (_, pkt) = rosc::decoder::decode_udp(&buf[..vmc_len]).unwrap();
        let OscPacket::Bundle(bundle) = pkt else {
            panic!("expected VMC OSC bundle");
        };
        assert!(!bundle.content.is_empty());

        bridge.trigger_animation("head_tilt").unwrap();
        let anim_len = vmc_rx.recv(&mut buf).unwrap();
        let (_, anim_pkt) = rosc::decoder::decode_udp(&buf[..anim_len]).unwrap();
        match anim_pkt {
            OscPacket::Message(msg) => {
                assert_eq!(msg.addr, "/VMC/Ext/Anim/Trigger");
                assert_eq!(msg.args[0], OscType::String("head_tilt".into()));
            }
            other => panic!("expected animation OSC message, got {other:?}"),
        }

        bridge
            .begin_speech_at(t0 + Duration::from_millis(30))
            .unwrap();
        let _ = mouth_rx.recv(&mut buf).unwrap();

        assert!(
            bridge
                .push_mouth(0.65, t0 + Duration::from_millis(60))
                .unwrap()
        );
        let mouth_len = mouth_rx.recv(&mut buf).unwrap();
        let mouth_str = String::from_utf8_lossy(&buf[..mouth_len]);
        assert!(mouth_str.contains("jawOpen-65|"));

        let reset = bridge.reset_at(t0 + Duration::from_millis(120)).unwrap();
        assert_eq!(reset.expression, ExpressionPreset::Neutral);
        assert_eq!(reset.activity, "idle");
        assert!(reset.packets_sent >= 4);
    }

    #[test]
    fn connected_bridge_survives_unbound_udp_receiver_gracefully() {
        // Bind and immediately drop sockets to obtain unused localhost ports.
        let vmc_port = {
            let s = UdpSocket::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
            s.local_addr().unwrap().port()
        };
        let mouth_port = {
            let s = UdpSocket::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
            s.local_addr().unwrap().port()
        };

        let mut bridge = WarudoBridge::connect(vmc_port, mouth_port).unwrap();
        let t0 = Instant::now();
        // Multiple rapid sends to unbound ports on Windows may trigger ConnectionReset;
        // WarudoBridge must remain operational and update state cleanly.
        for i in 0..4 {
            let t = t0 + Duration::from_millis(i * 40);
            let snap = bridge.set_expression_at("surprised", 0.9, t).unwrap();
            assert_eq!(snap.expression, ExpressionPreset::Surprised);
            let anim = bridge.trigger_animation("nod").unwrap();
            assert_eq!(anim.last_animation.as_deref(), Some("nod"));
        }
    }
}
