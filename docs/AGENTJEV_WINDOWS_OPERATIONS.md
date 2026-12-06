# AgentJev in Aura: Verified Windows Operations Notes

## Scope and status

Aura calls AgentJev over HTTP at `http://127.0.0.1:8149`. AgentJev scores typed questions over the state and candidate descriptions Aura submits; Aura still owns argument construction, authorization, confirmation, and tool execution. Upstream documents zero decoded output tokens and Boolean, Choice, and Score responses. Its published benchmark is not an Aura task-quality evaluation.

The Aura integration is feature-flagged off by default. It is not ready for production routing until the Phase 1 Aura-specific evaluation is run and accepted. Unit tests do not verify a live AgentJev service or Windows/CUDA compatibility.

## Pinned Windows setup

Use the [AgentJev repository](https://github.com/malevrigns/agent-jev) for upstream code and artifact provenance. For a reproducible run, pin both the code and the model snapshots. The live laptop check on 2026-10-04 used code commit `1c2c1b1ae1dc427d4cc851ef7460a1112b0cb3e1`, AgentJev v1 weight revision `7d433994fbde17a3f0993c2f2b02fe8ca1370db1`, and Qwen3 base revision `c1899de289a04d12100db370d81485cdf75e47ca`.

The upstream fetcher pins and verifies the AgentJev v1 files, but its default base-model snapshot is floating. Use `--skip-base-model` and fetch Qwen3 at the pinned revision:

```powershell
git clone https://github.com/malevrigns/agent-jev.git
Set-Location agent-jev
git checkout --detach 1c2c1b1ae1dc427d4cc851ef7460a1112b0cb3e1
# Create a Python 3.11 environment and install the PyTorch build for this GPU.
# The validated laptop stack used torch 2.6.0+cu124 and transformers 4.51.3.
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install torch==2.6.0+cu124 --index-url https://download.pytorch.org/whl/cu124
pip install -r requirements.txt transformers==4.51.3 huggingface_hub==0.30.2 safetensors==0.5.3
python fetch_v1_weights.py --skip-base-model
python -c "from huggingface_hub import snapshot_download; snapshot_download('Qwen/Qwen3-0.6B', revision='c1899de289a04d12100db370d81485cdf75e47ca', local_dir='models/Qwen3-0.6B')"
```

The upstream weight fetcher pins and verifies the v1 files, then prints the service command. Its documented command is:

```powershell
python -m jev_service.server `
  --checkpoint agentjev_v1.pt `
  --model-path models/Qwen3-0.6B `
  --temperatures temperatures.json `
  --port 8149
```

Upstream says the service binds to loopback. Confirm the actual bind and loaded model using `GET http://127.0.0.1:8149/health` and `GET http://127.0.0.1:8149/api/info`. Do not use the nonexistent `uvicorn agent_jev.server:app` command or assume a repository-provided Aura PowerShell wrapper exists.

## Aura configuration

Aura reads these settings (environment variables override `.env`/configuration):

```dotenv
AURA_JEV_ENABLED=0
AURA_MCP_JEV_ONLY=0
AURA_JEV_ENDPOINT=http://127.0.0.1:8149
AURA_JEV_TIMEOUT=5.0
AURA_JEV_CONFIDENCE_THRESHOLD=0.60
AURA_JEV_MARGIN_THRESHOLD=0.10
```

Keep `AURA_JEV_ENABLED=0` until an Aura-specific evaluation has been run and reviewed. If enabling JEV-only MCP mode, set both `AURA_JEV_ENABLED=1` and `AURA_MCP_JEV_ONLY=1`; if JEV is disabled while JEV-only remains set, Aura exposes no MCP tools and rejects tool calls.

## API and confirmation behavior

Aura sends one `{ "state": ..., "questions": [...] }` request to `POST /api/evaluate` and expects one result with `api_version: agentjev.decision.v1`. Current upstream examples call each answer's full probability map `distribution`; the adapter accepts that field and the older `probabilities` spelling. Choice probabilities express preference among submitted options; they are not independent action success probabilities.

In JEV-only mode, MCP exposes only `aura_jev_task` and rejects direct calls to hidden tool names. If an action needs confirmation, Aura returns a confirmation ID and session ID. The follow-up call must include both IDs and `action="confirm"` or `action="cancel"`; the pending confirmation is in-memory, expires after five minutes, and is single-use. Restarting Aura clears pending confirmations. Cancellation applies only before execution begins; no in-flight cancellation API is implemented.

## Live laptop check and known limits

- On 2026-10-04, the pinned service started on an RTX 4060 Laptop GPU (8 GB VRAM, driver 617.14), Python 3.11.15, CUDA 12.4, torch 2.6.0+cu124, and transformers 4.51.3. Its loopback `/health` and `/api/info` endpoints returned `agentjev.decision.v1`; the local converted checkpoint SHA-256 was `b3db34e358299c46255411f4cbcc56fb204d035079a6cdbfda00dfc201839be6`.
- A draft Aura dev/calibration run contacted the local scoring endpoint but executed no Aura tools. One mismatched high-impact candidate (battery request paired with turning on the flashlight) was accepted at `P(true)=0.640` with the current `0.60` threshold. The candidate still carries Aura's dangerous risk and requires confirmation, but this is a clear reason not to enable JEV routing. The corpus labels are drafts; the holdout has not been run.
- The first request after model load took about 1.07 s; warmed scoring calls in these small cases ranged about 59–119 ms. GPU use was about 4.3/8.0 GiB after the run. This is one laptop measurement, not a resource guarantee.
- Aura's unit tests validate the adapter contract with mocked HTTP responses. The live smoke test and small draft evaluation do not replace a reviewed, frozen Aura task-quality evaluation.
- The character ceiling in Aura is an additional conservative request bound; upstream separately enforces the checkpoint's token ceiling.
- Idempotency keys are recorded in candidates but are not yet used as a deduplication store. Do not retry an uncertain side-effecting operation automatically.
- Confirmation records are process-local and are not durably stored or bound to an authenticated user identity beyond the required session ID.
- No general Windows hardware/resource minimum has been established. Only the machine/stack above was verified.

## Rollback

Set `AURA_JEV_ENABLED=0` and restart Aura. With `AURA_MCP_JEV_ONLY=0`, the standard MCP catalog is available again. Do not leave JEV-only mode enabled after disabling JEV: that combination intentionally fails closed with an empty tool list.

## References

- [AgentJev README and service instructions](https://github.com/malevrigns/agent-jev)
- [AgentJev service README](https://github.com/malevrigns/agent-jev/blob/main/jev_service/README.md)
- [AgentJev API client](https://github.com/malevrigns/agent-jev/blob/main/agentjev_client.py)
