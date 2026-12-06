use std::collections::BTreeMap;
use std::time::Instant;

use crate::{
    vmc::{ExpressionError, VmcExpressions},
    warudo::{MouthTurn, WarudoError, WarudoMouth},
};

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum AvatarActivity {
    #[default]
    Idle,
    Listening,
    Thinking,
    Speaking,
}

/// Canonical Warudo/VRM blendshape mapping for Yuna's six mood states.
pub fn default_vrm_mood_mapping() -> BTreeMap<String, String> {
    BTreeMap::from([
        ("happy".into(), "Joy".into()),
        ("curious".into(), "Surprised".into()),
        ("focused".into(), "Angry".into()),
        ("teasing".into(), "Fun".into()),
        ("sleepy".into(), "Sorrow".into()),
    ])
}

/// Coordinated Warudo scene controller owning both VMC expression blendshapes
/// and iFacialMocap lip-sync mouth frames on IPv4 loopback.
pub struct WarudoSceneController {
    expressions: VmcExpressions,
    mouth: WarudoMouth,
    revision: u64,
    active_turn: Option<MouthTurn>,
    mouth_seq: u64,
    activity: AvatarActivity,
}

impl WarudoSceneController {
    pub fn connect(
        vmc_port: u16,
        mouth_port: u16,
        mapping: BTreeMap<String, String>,
    ) -> Result<Self, SceneError> {
        let expressions = VmcExpressions::connect(vmc_port, mapping)?;
        let mouth = WarudoMouth::connect(mouth_port)?;
        Ok(Self {
            expressions,
            mouth,
            revision: 0,
            active_turn: None,
            mouth_seq: 0,
            activity: AvatarActivity::Idle,
        })
    }

    pub fn activity(&self) -> AvatarActivity {
        self.activity
    }

    pub fn set_mood(&mut self, mood: &str, intensity: f32, now: Instant) -> Result<(), SceneError> {
        self.revision = self.revision.saturating_add(1);
        let expression = if mood.eq_ignore_ascii_case("neutral") {
            None
        } else {
            Some(mood)
        };
        self.expressions
            .submit(self.revision, expression, intensity.clamp(0.0, 1.0))?;
        self.expressions.tick(now)?;
        Ok(())
    }

    pub fn set_activity(&mut self, activity: AvatarActivity) {
        self.activity = activity;
    }

    pub fn begin_speech_turn(&mut self, now: Instant) -> Result<MouthTurn, SceneError> {
        let turn = self.mouth.begin();
        self.active_turn = Some(turn);
        self.mouth_seq = 0;
        self.activity = AvatarActivity::Speaking;
        self.mouth.submit(turn, 0, 0.0)?;
        self.mouth.tick(now)?;
        Ok(turn)
    }

    pub fn push_mouth_amplitude(
        &mut self,
        turn: MouthTurn,
        amplitude: f64,
        now: Instant,
    ) -> Result<bool, SceneError> {
        if self.active_turn != Some(turn) {
            return Ok(false);
        }
        self.mouth_seq = self.mouth_seq.saturating_add(1);
        self.mouth.submit(turn, self.mouth_seq, amplitude)?;
        Ok(self.mouth.tick(now)?)
    }

    pub fn end_speech_turn(&mut self, turn: MouthTurn, now: Instant) -> Result<(), SceneError> {
        if self.mouth.end(turn) {
            self.active_turn = None;
            self.activity = AvatarActivity::Idle;
            self.mouth.tick(now)?;
        }
        Ok(())
    }

    pub fn reset_neutral(&mut self, now: Instant) -> Result<(), SceneError> {
        self.activity = AvatarActivity::Idle;
        if let Some(turn) = self.active_turn.take() {
            self.mouth.end(turn);
            self.mouth.tick(now)?;
        }
        self.expressions.clear()?;
        Ok(())
    }
}

#[derive(Debug, thiserror::Error)]
pub enum SceneError {
    #[error(transparent)]
    Expression(#[from] ExpressionError),
    #[error(transparent)]
    Mouth(#[from] WarudoError),
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::net::{Ipv4Addr, UdpSocket};
    use std::time::Duration;

    #[test]
    fn coordinates_vmc_expressions_and_ifacialmocap_mouth_on_loopback() {
        let vmc_rx = UdpSocket::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
        vmc_rx
            .set_read_timeout(Some(Duration::from_millis(500)))
            .unwrap();
        let mouth_rx = UdpSocket::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
        mouth_rx
            .set_read_timeout(Some(Duration::from_millis(500)))
            .unwrap();

        let mut scene = WarudoSceneController::connect(
            vmc_rx.local_addr().unwrap().port(),
            mouth_rx.local_addr().unwrap().port(),
            default_vrm_mood_mapping(),
        )
        .unwrap();

        let t0 = Instant::now();
        scene.set_mood("happy", 0.85, t0).unwrap();
        let mut vmc_buf = [0u8; 1024];
        let vmc_len = vmc_rx.recv(&mut vmc_buf).unwrap();
        assert!(vmc_len > 0);

        let turn = scene
            .begin_speech_turn(t0 + Duration::from_millis(30))
            .unwrap();
        assert_eq!(scene.activity(), AvatarActivity::Speaking);
        scene
            .push_mouth_amplitude(turn, 0.72, t0 + Duration::from_millis(80))
            .unwrap();
        let mut mouth_buf = [0u8; 2048];
        let mouth_len = mouth_rx.recv(&mut mouth_buf).unwrap();
        assert!(String::from_utf8_lossy(&mouth_buf[..mouth_len]).contains("jawOpen"));

        scene
            .reset_neutral(t0 + Duration::from_millis(140))
            .unwrap();
        assert_eq!(scene.activity(), AvatarActivity::Idle);
    }
}
