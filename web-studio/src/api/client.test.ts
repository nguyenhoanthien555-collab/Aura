import { describe, expect, it, vi, afterEach } from 'vitest';
import { ApiError, buildMindStreamUrl, buildTrackingWsUrl, yunaApi } from './client';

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

  it('loads beatmaps, runs headless osu! simulation, reads status, and stops safely', async () => {
    const sampleBeatmap = {
      title: 'Rhythm Calibration',
      artist: 'Yuna Demo',
      creator: 'Yuna',
      version: 'Headless Test',
      mode: 0,
      total_objects: 18,
      circles: 15,
      sliders: 2,
      spinners: 1,
      duration_ms: 6320,
      cs: 4,
      ar: 9,
      od: 7,
      hp: 5,
    };
    const sampleReport = {
      beatmap: sampleBeatmap,
      completed: true,
      aborted_reason: null,
      hits_300: 18,
      hits_100: 0,
      hits_50: 0,
      misses: 0,
      max_combo: 18,
      final_combo: 18,
      score: 7995,
      accuracy_pct: 100,
      cursor_moves: 180,
      key_presses: 18,
      key_releases: 18,
      simulated_duration_ms: 6320,
      safety_audit: {
        disarmed_by_default: true,
        kill_switch_checked: true,
        window_focus_checked: true,
        viewport_bound_checked: true,
        cursor_within_viewport: true,
        keys_released_on_exit: true,
        zero_real_os_input: true,
      },
      brain_prompts: ['[osu!] Map started: "Yuna Demo - Rhythm Calibration [Headless Test]"'],
    };

    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ ok: true, beatmap: sampleBeatmap }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        }),
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ ok: true, report: sampleReport }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        }),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            armed: false,
            kill_switch: false,
            bound_window: null,
            live_window: { hwnd: 0, pid: 0, viewport: [0, 0, 0, 0], focused: false, valid: false },
            mode: 'headless_ready',
            osu_install_detected: true,
            osu_install_path: 'C:/Users/Hoan Thien/AppData/Local/osulazer/osu!.exe',
            guest_offline_confirmed: false,
            loaded_source: 'builtin:demo',
            loaded_beatmap: sampleBeatmap,
            last_simulation: sampleReport,
            recent_brain_events: sampleReport.brain_prompts,
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        ),
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ ok: true, armed: false, mode: 'stopped' }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        }),
      );
    vi.stubGlobal('fetch', fetchMock);

    const loaded = await yunaApi.loadOsuBeatmap({ source: 'demo' }, 'osu-tok');
    expect(loaded.beatmap.total_objects).toBe(18);

    const sim = await yunaApi.runOsuSimulation({ inject_fault: 'none' }, 'osu-tok');
    expect(sim.report.completed).toBe(true);
    expect(sim.report.safety_audit.zero_real_os_input).toBe(true);

    const st = await yunaApi.getOsuStatus('osu-tok');
    expect(st.armed).toBe(false);
    expect(st.osu_install_detected).toBe(true);

    const stopped = await yunaApi.stopOsuSession('osu-tok');
    expect(stopped.mode).toBe('stopped');
    expect(fetchMock).toHaveBeenCalledTimes(4);
  });

  it('searches songs, queues viewer requests, auto-picks, activates game mode, and plays next song', async () => {
    const sampleSong = {
      id: 'builtin:sakura-stream',
      title: 'Sakura Stream Warmup',
      artist: 'Yuna Practice',
      creator: 'Yuna',
      version: 'Easy',
      source: 'builtin_demo',
      path: null,
      beatmapset_id: null,
      download_url: null,
      cs: 3.5,
      ar: 8,
      od: 6,
      hp: 4,
      duration_ms: 3000,
      total_objects: 12,
      circles: 11,
      sliders: 1,
      spinners: 0,
      star_rating: null,
      tags: ['sakura'],
    };
    const sampleQueueItem = {
      id: 'req-1',
      requester: 'minh_tiktok',
      raw_query: 'sakura',
      matched: sampleSong,
      status: 'queued',
      requested_at_ms: 1000,
    };

    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({ ok: true, query: 'sakura', include_online: false, results: [sampleSong] }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        ),
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ outcome: { outcome: 'queued' }, song_request: sampleQueueItem }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        }),
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ ok: true, item: { ...sampleQueueItem, id: 'req-2' } }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        }),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({ ok: true, status: { active: true, play_mode: 'headless' } }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        ),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            ok: true,
            played_entry: sampleSong,
            request_id: 'req-1',
            report: { completed: true, accuracy_pct: 100 },
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        ),
      );
    vi.stubGlobal('fetch', fetchMock);

    const searched = await yunaApi.searchOsuSongs('sakura', false, 12, 'osu-tok');
    expect(searched.results[0].title).toBe('Sakura Stream Warmup');

    const chat = await yunaApi.ingestStreamChat('minh_tiktok', '!req sakura', 'osu-tok');
    expect(chat.song_request?.requester).toBe('minh_tiktok');

    const auto = await yunaApi.autoPickOsuSong('chill', 'osu-tok');
    expect(auto.item.id).toBe('req-2');

    const act = await yunaApi.activateOsuMode({ active: true, mode: 'headless' }, 'osu-tok');
    expect(act.ok).toBe(true);

    const played = await yunaApi.playOsuSong({ next_in_queue: true, mode: 'headless' }, 'osu-tok');
    expect(played.played_entry?.title).toBe('Sakura Stream Warmup');
    expect(fetchMock).toHaveBeenCalledTimes(5);
  });

  it('downloads .osz beatmap and triggers in-game import / overlay endpoints', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            ok: true,
            beatmapset_id: 777001,
            osz_path: 'data/osu_downloads/777001.osz',
            extract_dir: 'data/osu_songs/set_777001',
            extracted_maps: [],
            in_game_import: {
              attempted: false,
              imported: false,
              status: 'headless_dry_run',
              osu_exe: 'C:/Users/Hoan Thien/AppData/Local/osulazer/current/osu!.exe',
              osz_path: 'data/osu_downloads/777001.osz',
              deep_link: 'osu://s/777001',
              command_preview: null,
            },
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        ),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            ok: true,
            in_game_import: {
              attempted: false,
              imported: false,
              status: 'headless_dry_run',
              osu_exe: null,
              osz_path: null,
              deep_link: 'osu://s/777001',
              command_preview: null,
            },
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        ),
      );
    vi.stubGlobal('fetch', fetchMock);

    const dl = await yunaApi.downloadOsuBeatmap(
      { beatmapset_id: 777001, import_to_game: true },
      'osu-tok',
    );
    expect(dl.beatmapset_id).toBe(777001);
    expect(dl.in_game_import.status).toBe('headless_dry_run');

    const opened = await yunaApi.openOsuInGame({ beatmapset_id: 777001, overlay: true }, 'osu-tok');
    expect(opened.in_game_import.deep_link).toBe('osu://s/777001');
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it('switches Yuna mood, handles mood-filtered song decline, force override, and pending review approval', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ mood: 'sleepy', previous: 'neutral', changed: true }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        }),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            ok: true,
            declined: true,
            query: 'odyssey',
            item: null,
            decision: {
              verdict: 'declined',
              reason_code: 'declined_by_mood',
              explanation_vi: 'Hôm nay Yuna hơi sleepy nên chưa đủ sức ôm bài dài 6:30.',
              willingness_score: 0.12,
              duration_secs: 390,
              queue_pending: 0,
              mood: 'sleepy',
            },
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        ),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            ok: true,
            declined: false,
            item: {
              id: 'req-9',
              requester: 'host',
              raw_query: 'odyssey',
              matched: null,
              status: 'queued',
              requested_at_ms: 2000,
            },
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        ),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            ok: true,
            id: 'req-10',
            item: {
              id: 'req-10',
              requester: 'viewer',
              raw_query: 'odyssey',
              matched: null,
              status: 'queued',
              requested_at_ms: 2500,
            },
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        ),
      );
    vi.stubGlobal('fetch', fetchMock);

    const moodRes = await yunaApi.setBrainMood('sleepy', 'osu-tok');
    expect(moodRes.mood).toBe('sleepy');

    const declinedRes = await yunaApi.requestOsuSong(
      { requester: 'viewer_1', query: 'odyssey' },
      'osu-tok',
    );
    expect(declinedRes.declined).toBe(true);
    expect(declinedRes.decision?.verdict).toBe('declined');

    const forcedRes = await yunaApi.requestOsuSong(
      { requester: 'host', query: 'odyssey', force_accept: true },
      'osu-tok',
    );
    expect(forcedRes.item?.status).toBe('queued');

    const approvedRes = await yunaApi.approveOsuQueueItem('req-10', 'osu-tok');
    expect(approvedRes.ok).toBe(true);
    expect(approvedRes.item?.status).toBe('queued');
    expect(fetchMock).toHaveBeenCalledTimes(4);
  });

  it('triggers F9 soft-stop outro without activating kill-switch', async () => {
    const outroPayload = {
      ok: true,
      soft_stopped: true,
      kill_switch_active: false,
      tts_and_agy_alive: true,
      outro_prompt: '[GAME_SOFT_STOPPED_OUTRO] Đã nghỉ game osu! để nói chuyện chào viewers.',
      outro_spoken_vi:
        'Yuna tạm cất chuột nghỉ osu! nha mọi người, mình ngồi nói chuyện thêm chút rồi chào tạm biệt nè!',
    };
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(outroPayload), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    );
    vi.stubGlobal('fetch', fetchMock);

    const res = await yunaApi.softStopOsuForOutro('outro-tok');
    expect(res).toEqual(outroPayload);
    expect(res.kill_switch_active).toBe(false);
    expect(res.tts_and_agy_alive).toBe(true);

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe('/api/game/osu/soft-stop');
    expect(init.method).toBe('POST');
    expect((init.headers as Headers).get('Authorization')).toBe('Bearer outro-tok');
  });

  it('checks status, connects, and disconnects the TikTok Live chat bridge', async () => {
    const idleStatus = { running: false, username: null, script_available: true };
    const connectedStatus = { ok: true, running: true, username: 'yuna_live', script_available: true };
    const disconnectedStatus = { ok: true, running: false, username: null, script_available: true };

    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(JSON.stringify(idleStatus), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        }),
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify(connectedStatus), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        }),
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify(disconnectedStatus), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        }),
      );
    vi.stubGlobal('fetch', fetchMock);

    const st = await yunaApi.getTikTokBridgeStatus('tt-tok');
    expect(st.running).toBe(false);
    expect(st.script_available).toBe(true);

    const conn = await yunaApi.connectTikTokBridge('@yuna_live', 'tt-tok');
    expect(conn.running).toBe(true);
    expect(conn.username).toBe('yuna_live');

    const [connUrl, connInit] = fetchMock.mock.calls[1] as [string, RequestInit];
    expect(connUrl).toBe('/api/stream/tiktok/connect');
    expect(connInit.method).toBe('POST');
    expect(connInit.body).toBe(JSON.stringify({ username: '@yuna_live' }));
    expect((connInit.headers as Headers).get('Authorization')).toBe('Bearer tt-tok');

    const disc = await yunaApi.disconnectTikTokBridge('tt-tok');
    expect(disc.running).toBe(false);
    expect(disc.username).toBeNull();

    const [discUrl, discInit] = fetchMock.mock.calls[2] as [string, RequestInit];
    expect(discUrl).toBe('/api/stream/tiktok/disconnect');
    expect(discInit.method).toBe('POST');
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });

  it('calls 1-click go-live, stop-live, preflight, and calibration endpoints with auth', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            ok: true,
            preflight: { ready_for_live: true, osu_running: true, issues: [] },
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        ),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            ok: true,
            calibration: { offset_x_px: 4, offset_y_px: -2, scale_mult: 1.0, audio_offset_ms: -10 },
            probe: null,
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        ),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            ok: true,
            is_live: true,
            steps: [{ step: 'gameplay', ok: true }],
            live_status: { is_live: true, gameplay_mode: 'auto_dj_and_takeover' },
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        ),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            ok: true,
            mode: 'soft_outro',
            is_live: false,
            live_status: { is_live: false },
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        ),
      );
    vi.stubGlobal('fetch', fetchMock);

    const pf = await yunaApi.getOsuPreflight('live-tok');
    expect(pf.preflight.ready_for_live).toBe(true);

    const cal = await yunaApi.calibrateOsu({ offset_x_px: 4, audio_offset_ms: -10 }, 'live-tok');
    expect(cal.calibration.audio_offset_ms).toBe(-10);

    const live = await yunaApi.goLive(
      { tiktok_username: 'yuna_live', gameplay_mode: 'auto_dj_and_takeover',
        stage: { mode: '3d', bg: 'transparent', camera: 'full', fps: 60 } },
      'live-tok',
    );
    expect(live.is_live).toBe(true);
    expect(JSON.parse(fetchMock.mock.calls[2][1].body).stage).toEqual({
      mode: '3d', bg: 'transparent', camera: 'full', fps: 60,
    });

    const stopped = await yunaApi.stopLive('soft_outro', 'live-tok');
    expect(stopped.is_live).toBe(false);
    expect(fetchMock).toHaveBeenCalledTimes(4);
  });

  it('builds tracking WebSocket URL and reads/posts tracking status & frame', async () => {
    expect(buildTrackingWsUrl('', 'subscriber')).toContain('/ws/tracking?role=subscriber');
    expect(buildTrackingWsUrl('cam tok', 'publisher')).toContain(
      '/ws/tracking?role=publisher&token=cam+tok',
    );

    const statusPayload = {
      active: true,
      source: 'webcam_mediapipe',
      publisher_count: 1,
      subscriber_count: 2,
      last_frame_ms: 1765000000000,
      last_frame: {
        active: true,
        ts: 1765000000000,
        source: 'webcam_mediapipe',
        head: { yaw: 0.2, pitch: -0.1, roll: 0.05, x: 0, y: 0 },
        eyes: { blinkLeft: 0, blinkRight: 0, gazeX: 0, gazeY: 0 },
        mouth: { open: 0.4, aa: 0.4, ih: 0, ou: 0, ee: 0, oh: 0 },
        expressions: { smile: 0.5, browUp: 0, browDown: 0, frown: 0 },
      },
    };
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(JSON.stringify(statusPayload), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        }),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({ ok: true, frame: statusPayload.last_frame, status: statusPayload }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        ),
      );
    vi.stubGlobal('fetch', fetchMock);

    const st = await yunaApi.getTrackingStatus('cam-tok');
    expect(st.active).toBe(true);
    expect(st.subscriber_count).toBe(2);

    const pushed = await yunaApi.pushTrackingFrame(statusPayload.last_frame, 'cam-tok');
    expect(pushed.ok).toBe(true);
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });
});
