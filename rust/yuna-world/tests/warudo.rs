use std::net::{Ipv4Addr, UdpSocket};
use std::time::{Duration, Instant};

use yuna_world::warudo::{FRAME_INTERVAL, WarudoMouth, mouth_packet};

fn frame(receiver: &UdpSocket) -> Vec<u8> {
    let mut bytes = vec![0; 2048];
    let count = receiver.recv(&mut bytes).unwrap();
    bytes.truncate(count);
    bytes
}

#[test]
fn i_facials_round_and_clamp_to_the_python_wire_contract() {
    for (amplitude, percent) in [(0.125, 12), (0.375, 38), (-2.0, 0), (1.2, 100)] {
        let packet = mouth_packet(amplitude).unwrap();
        assert!(packet.contains(&format!("jawOpen-{percent}|")));
        assert!(packet.starts_with("eyeBlink_L-0|eyeBlink_R-0|"));
        assert!(packet.ends_with("=head#0,0,0,0,0,0|rightEye#0,0,0|leftEye#0,0,0|"));
    }
    assert!(mouth_packet(f64::NAN).is_err());
}

#[test]
fn loopback_coalesces_frames_and_closed_turn_cannot_reopen_mouth() {
    let receiver = UdpSocket::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
    receiver
        .set_read_timeout(Some(Duration::from_secs(1)))
        .unwrap();
    let start = Instant::now();
    let mut adapter = WarudoMouth::connect(receiver.local_addr().unwrap().port()).unwrap();
    assert!(adapter.tick(start).unwrap());
    assert_eq!(frame(&receiver), mouth_packet(0.0).unwrap().as_bytes());

    let old = adapter.begin();
    for sequence in 0..50 {
        assert!(adapter.submit(old, sequence, 0.75).unwrap());
    }
    assert!(!adapter.submit(old, 48, 0.94).unwrap());
    assert!(!adapter.tick(start + Duration::from_millis(1)).unwrap());
    assert!(adapter.tick(start + FRAME_INTERVAL).unwrap());
    assert_eq!(frame(&receiver), mouth_packet(0.75).unwrap().as_bytes());

    let current = adapter.begin();
    assert!(!adapter.end(old));
    assert!(!adapter.submit(old, 52, 0.91).unwrap());
    assert!(adapter.submit(current, 0, 0.5).unwrap());
    assert!(adapter.tick(start + FRAME_INTERVAL * 2).unwrap());
    assert_eq!(frame(&receiver), mouth_packet(0.5).unwrap().as_bytes());

    assert!(adapter.end(current));
    assert!(!adapter.submit(current, 1, 1.0).unwrap());
    assert!(adapter.tick(start + FRAME_INTERVAL * 3).unwrap());
    assert_eq!(frame(&receiver), mouth_packet(0.0).unwrap().as_bytes());
    assert!(!adapter.tick(start + FRAME_INTERVAL * 4).unwrap());
    assert!(adapter.tick(start + Duration::from_millis(310)).unwrap());
    assert_eq!(frame(&receiver), mouth_packet(0.0).unwrap().as_bytes());
}
