import { describe, expect, it, vi, afterEach } from 'vitest';
import { ApiError, buildMindStreamUrl, yunaApi } from './client';

describe('YUNA Web Studio API client', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('builds mind-stream URL with optional encoded token', () => {
    expect(buildMindStreamUrl('')).toBe('/api/brain/mind-stream');
    expect(buildMindStreamUrl('  ')).toBe('/api/brain/mind-stream');
    expect(buildMindStreamUrl('sec ret+1')).toBe('/api/brain/mind-stream?token=sec%20ret%2B1');
  });

  it('sends Bearer token and JSON body on autonomy level update', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ autonomy_level: 'L2', label: 'Co-pilot' }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    );
    vi.stubGlobal('fetch', fetchMock);

    const result = await yunaApi.setAutonomyLevel('L2', 'studio-tok');
    expect(result.autonomy_level).toBe('L2');

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe('/api/autonomy/level');
    expect(init.method).toBe('POST');
    expect(init.body).toBe(JSON.stringify({ level: 'L2' }));
    const headers = init.headers as Headers;
    expect(headers.get('Authorization')).toBe('Bearer studio-tok');
  });

  it('throws typed ApiError on SecretSanitizer 422 response', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          error: 'secret_redacted_or_rejected',
          message: 'secret rejected by SecretSanitizer',
        }),
        { status: 422, headers: { 'Content-Type': 'application/json' } },
      ),
    );
    vi.stubGlobal('fetch', fetchMock);

    const err = await yunaApi
      .updateCoreBlock('core_user_hoan_thien', { append: 'sk-1234567890123' })
      .catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err).toMatchObject({
      status: 422,
      code: 'secret_redacted_or_rejected',
    });
  });

  it('builds temporal graph query parameters cleanly', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ enabled: true, triples: [] }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    );
    vi.stubGlobal('fetch', fetchMock);

    await yunaApi.getTemporalGraph({
      entities: 'Yuna,Hoan Thien',
      valid_at: '2026-12-06T00:00:00Z',
      limit: 25,
    });

    const [url] = fetchMock.mock.calls[0] as [string];
    expect(url).toContain('/api/memory/temporal-graph?');
    expect(url).toContain('entities=Yuna%2CHoan+Thien');
    expect(url).toContain('valid_at=2026-12-06T00%3A00%3A00Z');
    expect(url).toContain('limit=25');
  });

  it('fetches ACP status with optional Bearer token', async () => {
    const payload = {
      enabled: true,
      connected: true,
      active_session_id: '0ac5a869-64cf-4afa-bb87-2da3fc0def15',
      model_id: 'gemini-4-hydrogen-low',
      workspace_dir: 'D:\\YUNA\\Yuna-VTuber',
      turns_total: 4,
      turns_failed: 0,
      turns_cancelled: 1,
      reconnects: 0,
      permission_denials: 0,
      input_tokens: 1200,
      output_tokens: 340,
      cached_read_tokens: 500,
      last_ttft_ms: 420,
      last_turn_ms: 1180,
      last_error: null,
    };
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(payload), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    );
    vi.stubGlobal('fetch', fetchMock);

    const status = await yunaApi.getAcpStatus('acp-tok');
    expect(status).toEqual(payload);

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe('/api/acp/status');
    expect(init.method).toBe('GET');
    expect((init.headers as Headers).get('Authorization')).toBe('Bearer acp-tok');
  });

  it('fetches Local LLM status and surfaces ApiError on 404', async () => {
    const payload = {
      state: 'unloaded',
      active_inferences: 0,
      idle_timeout_secs: 300,
      loaded_at_ms: null,
      last_used_at_ms: null,
      vram_released_verified: null,
      last_error: null,
      free_ram_mb: 18432,
      free_vram_mb: 11200,
    };
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(JSON.stringify(payload), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        }),
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ message: 'Not Found' }), {
          status: 404,
          headers: { 'Content-Type': 'application/json' },
        }),
      );
    vi.stubGlobal('fetch', fetchMock);

    const status = await yunaApi.getLocalLlmStatus();
    expect(status).toEqual(payload);
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe('/api/local-llm/status');
    expect(init.method).toBe('GET');

    const err = await yunaApi.getLocalLlmStatus().catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err).toMatchObject({ status: 404, code: 'http_404' });
  });

  it('triggers voice barge-in via POST /api/voice/barge-in', async () => {
    const payload = {
      ok: true,
      cancelled_acp: true,
      voice_state: 'interrupted',
      generation: 7,
    };
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(payload), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    );
    vi.stubGlobal('fetch', fetchMock);

    const resp = await yunaApi.triggerVoiceBargeIn('voice-tok');
    expect(resp).toEqual(payload);

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe('/api/voice/barge-in');
    expect(init.method).toBe('POST');
    expect((init.headers as Headers).get('Authorization')).toBe('Bearer voice-tok');
  });

  it('launches, inspects, and closes the dedicated stage window', async () => {
    const runningStatus = {
      running: true,
      backend: 'tauri_transparent',
      window_title: 'YUNA Live Stage',
      stage_url: 'http://127.0.0.1:8012/studio?output=transparent&mode=2d&camera=portrait&fps=30',
      mode: '2d',
      bg: 'transparent',
      camera: 'portrait',
      fps: 30,
      width: 540,
      height: 810,
      always_on_top: false,
      pid: 4242,
    };
    const closedStatus = { ...runningStatus, running: false, backend: 'none', pid: null };
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(JSON.stringify(runningStatus), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        }),
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify(runningStatus), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        }),
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify(closedStatus), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        }),
      );
    vi.stubGlobal('fetch', fetchMock);

    const launched = await yunaApi.launchStageWindow(
      { mode: '2d', bg: 'transparent', camera: 'portrait', fps: 30, always_on_top: false },
      'stage-tok',
    );
    expect(launched.running).toBe(true);
    expect(launched.backend).toBe('tauri_transparent');

    const status = await yunaApi.getStageStatus('stage-tok');
    expect(status.window_title).toBe('YUNA Live Stage');

    const closed = await yunaApi.closeStageWindow('stage-tok');
    expect(closed.running).toBe(false);
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });
});
