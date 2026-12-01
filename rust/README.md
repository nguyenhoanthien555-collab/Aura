# Yuna Rust foundation

This workspace builds the optional PyO3 modules for sentence streaming,
temporal helpers and sync hashing. Existing imports enable each module when
its wheel is installed. The Python implementations remain available in an
environment without the wheels.

| Crate | Python package | Contract |
| --- | --- | --- |
| `streaming-rs` | `streaming_rs` | Sentence boundaries, buffering and final flush |
| `temporal-rs` | `temporal_rs` | Time-zone aliases, day parts and timestamp validation |
| `sync-rs` | `sync_rs` | Canonical JSON and SHA-256 for sync, invocation and observation |

The sync path uses Python's serializer when byte-for-byte parity depends on
Python formatting, conversion or ASCII escaping. Other local Rust projects
retain their standalone manifests.

## Verify on Windows

Use Python 3.11, stable Rust and a clean Python environment with
`requirements.txt` installed. Set `YUNA_NATIVE_MODE=fallback` before running the
contract tests in the environment without wheels.

```powershell
cargo test --locked --workspace
cargo clippy --locked --workspace --all-targets -- -D warnings
python -m pip install "maturin>=1.9,<2"
$wheelhouse = Join-Path $PWD 'target/wheelhouse'
foreach ($crate in @('streaming-rs', 'sync-rs', 'temporal-rs')) {
    Push-Location "rust/$crate"
    try {
        maturin build --release --locked --out $wheelhouse
        if ($LASTEXITCODE) { throw "Wheel build failed for $crate" }
    } finally {
        Pop-Location
    }
}
$wheels = @(Get-ChildItem $wheelhouse -Filter '*.whl' | Select-Object -ExpandProperty FullName)
python -m pip install $wheels
$env:YUNA_NATIVE_MODE = 'native'
python -m pytest -q tests/test_native_foundation.py tests/test_temporal.py tests/test_observations.py tests/test_p4_distributed_sync.py tests/test_phase2_android_sync.py
```

The test checks use wheel-installed binaries under the active interpreter's
site-packages in native mode. CI runs Windows fallback and native jobs separately.

## Measure at the application boundary

Run the two commands from the repository root in separate Python environments
on the same machine. The script verifies the import mode and reports JSON with
median time per call and the 95th percentile of batch averages.

```powershell
python -m scripts.benchmark_native_foundation --mode fallback
python -m scripts.benchmark_native_foundation --mode native
```

The measurements include PyO3 conversion and the existing Python call path.
Model inference, provider network latency and audio are outside this benchmark.
