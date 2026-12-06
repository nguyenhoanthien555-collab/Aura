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
the saved scene alone. The optional desktop VMC expression adapter below
requires its own scene mapping. The default startup paths have no
dependency on either adapter.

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

## Select the Windows desktop adapter

Install the optional `yuna-voice` Maturin wheel and add a VMC receiver to the
selected local Warudo scene. Use the receiver port and the names of the
model's actual expressions. This mapping is illustrative.

```yaml
avatar:
  enabled: true
  backend: warudo_vmc
  vmc_port: 39539
  vmc_expressions:
    happy: JoyPreset
    surprised: SurprisePreset
```

The desktop avatar keeps using its expression director for moods,
temporary expressions and state changes. One worker samples the latest
expression and Rust coalesces updates, periodically refreshes the current
values, and sends a neutral bundle on shutdown. The worker never opens
a microphone or Warudo. Keep mouth animation on the existing iFacialMocap
path and reserve a distinct set of model blendshapes for VMC expressions.
