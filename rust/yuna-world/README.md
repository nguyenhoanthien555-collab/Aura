# Rust Warudo mouth adapter

The initial adapter matches the local saved Warudo scene's iFacialMocap
mouth receiver on IPv4 loopback. It emits a standard 52-channel frame
with the normalized mouth amplitude mapped to `jawOpen`. The scene
maps that channel to the selected avatar's mouth.

An event loop can call `begin`, submit increasing frame numbers, then
`end` when playback stops. The adapter retains only the newest level,
rejects obsolete turns and sequences, and sends at most one level per
20 ms. It sends a periodic refresh for a newly connected receiver.
Opening a socket does not confirm that Warudo rendered a frame.

```powershell
cargo test --locked -p yuna-world
```

The fixture uses an ephemeral loopback receiver and leaves Warudo and
the saved scene alone. Expression and motion control require a separate
scene mapping and use case. The existing Python and Android startup
paths have no dependency on this preview.

## Model expressions over VMC

`vmc::VmcExpressions` is an optional loopback adapter for a scene with
the Warudo VMC receiver. Supply the model's case-sensitive blendshape
names keyed by existing Yuna expression names, then send selected
expressions with increasing state revisions. The adapter sends the
configured blendshape values and `Blend/Apply` in one OSC bundle.
Unmapped expressions clear the blendshapes owned by this adapter.
This path requires its own scene setup. The closed-loop test decodes
the OSC bundle at an ephemeral receiver and verifies value order,
stale revision rejection and clearing.

[Warudo VMC setup](https://docs.warudo.app/docs/mocap/vmc) and the
[VMC protocol](https://protocol.vmc.info/english.html) define the receiver
and message formats.
