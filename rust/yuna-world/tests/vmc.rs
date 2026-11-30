use std::collections::BTreeMap;
use std::net::{Ipv4Addr, UdpSocket};
use std::time::{Duration, Instant};

use rosc::{OscPacket, OscType, decoder};
use yuna_world::vmc::VmcExpressions;

fn receive(receiver: &UdpSocket) -> Vec<(String, f32)> {
    let mut bytes = [0; 4096];
    let size = receiver.recv(&mut bytes).unwrap();
    let (remaining, packet) = decoder::decode_udp(&bytes[..size]).unwrap();
    assert!(remaining.is_empty());
    let OscPacket::Bundle(mut bundle) = packet else {
        panic!("expected an OSC expression bundle");
    };
    let OscPacket::Message(apply) = bundle.content.pop().unwrap() else {
        panic!("expected an OSC apply message");
    };
    assert_eq!(apply.addr, "/VMC/Ext/Blend/Apply");
    assert!(apply.args.is_empty());
    bundle
        .content
        .into_iter()
        .map(|packet| {
            let OscPacket::Message(value) = packet else {
                panic!("expected an OSC value message");
            };
            assert_eq!(value.addr, "/VMC/Ext/Blend/Val");
            match value.args.as_slice() {
                [OscType::String(name), OscType::Float(weight)] => (name.clone(), *weight),
                _ => panic!("unexpected blendshape arguments"),
            }
        })
        .collect()
}

#[test]
fn model_mapping_coalesces_and_clears_old_expression_before_apply() {
    let receiver = UdpSocket::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
    receiver
        .set_read_timeout(Some(Duration::from_secs(1)))
        .unwrap();
    let port = receiver.local_addr().unwrap().port();
    let mapping = BTreeMap::from([
        ("happy".into(), "JoyPreset".into()),
        ("surprised".into(), "SurprisePreset".into()),
    ]);
    let mut adapter = VmcExpressions::connect(port, mapping).unwrap();
    let start = Instant::now();
    assert!(adapter.tick(start).unwrap());
    assert_eq!(
        receive(&receiver),
        [("JoyPreset".into(), 0.0), ("SurprisePreset".into(), 0.0)]
    );
    assert!(adapter.submit(7, Some("happy"), 1.0).unwrap());
    assert!(!adapter.tick(start + Duration::from_millis(5)).unwrap());
    assert!(adapter.submit(9, Some("surprised"), 0.8).unwrap());
    assert!(!adapter.submit(8, Some("happy"), 1.0).unwrap());
    assert!(adapter.tick(start + Duration::from_millis(25)).unwrap());
    assert_eq!(
        receive(&receiver),
        [("JoyPreset".into(), 0.0), ("SurprisePreset".into(), 0.8)]
    );
    assert!(adapter.submit(10, Some("neutral"), 1.0).unwrap());
    assert!(adapter.tick(start + Duration::from_millis(50)).unwrap());
    assert_eq!(
        receive(&receiver),
        [("JoyPreset".into(), 0.0), ("SurprisePreset".into(), 0.0)]
    );
}
