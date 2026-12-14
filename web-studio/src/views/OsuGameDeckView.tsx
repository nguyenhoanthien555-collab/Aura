import { useCallback, useEffect, useRef, useState } from 'react';
import {
  CheckCircle2,
  Coffee,
  Crosshair,
  Download,
  ExternalLink,
  FolderSearch,
  HeartPulse,
  ListMusic,
  MessageCircle,
  Music2,
  Play,
  Plus,
  Radio,
  RefreshCw,
  Search,
  ShieldCheck,
  SkipForward,
  Sparkles,
  Square,
  Star,
  Trash2,
  Wifi,
  WifiOff,
  Wrench,
} from 'lucide-react';
import { yunaApi } from '../api/client';
import type {
  MindSnapshotPayload,
  OsuCalibrationConfig,
  OsuCalibrationProbeResult,
  OsuCatalogEntry,
  OsuPlayMode,
  OsuPlayOutcomeKind,
  OsuPreflightReport,
  OsuSimulationReport,
  OsuSkillTier,
  OsuStatusResponse,
  SongFilterDecision,
  TikTokBridgeStatus,
} from '../types/yuna';

interface OsuGameDeckViewProps {
  token: string;
}

function sourceLabel(source: OsuCatalogEntry['source']): { text: string; tone: string } {
  switch (source) {
    case 'builtin_demo':
      return { text: 'Sẵn có', tone: 'mint' };
    case 'local_file':
      return { text: 'Thư viện máy', tone: 'violet' };
    case 'online_mirror':
      return { text: 'Mirror Online', tone: 'sky' };
  }
}

const MOOD_PRESETS: Array<{ id: string; label: string }> = [
  { id: 'focused', label: 'Tập trung' },
  { id: 'happy', label: 'Vui vẻ' },
  { id: 'curious', label: 'Tò mò' },
  { id: 'teasing', label: 'Nghịch' },
  { id: 'neutral', label: 'Bình thường' },
  { id: 'sleepy', label: 'Buồn ngủ' },
];

const SKILL_TIER_PRESETS: Array<{ id: OsuSkillTier; label: string }> = [
  { id: 'casual_5_star', label: '5★ Giải trí' },
  { id: 'expert_7_to_8_star', label: '7★–8★ Cao thủ' },
  { id: 'challenge_8_plus', label: '8★+ Thử thách' },
];

function formatStarRating(starRating?: number | null): string | null {
  if (typeof starRating !== 'number' || !Number.isFinite(starRating) || starRating <= 0) {
    return null;
  }
  return `${starRating.toFixed(2)}★`;
}

function hasScore(report: OsuSimulationReport): boolean {
  return report.safety_audit.zero_real_os_input || report.telemetry_source === 'tosu_websocket';
}

function outcomeBadge(
  outcome?: OsuPlayOutcomeKind,
  completed?: boolean,
): { text: string; tone: string } {
  switch (outcome) {
    case 'passed':
      return { text: 'PASS', tone: 'mint' };
    case 'clutch_passed':
      return { text: 'SUÝT FAIL · CLUTCH!', tone: 'sakura' };
    case 'failed':
      return { text: 'FAIL', tone: 'danger' };
    case 'aborted':
      return { text: 'NGẮT AN TOÀN', tone: 'amber' };
    default:
      return completed
        ? { text: 'PASS', tone: 'mint' }
        : { text: 'NGẮT AN TOÀN', tone: 'amber' };
  }
}

function formatDurationMmSs(ms: number): string {
  const secs = Math.max(0, Math.ceil(ms / 1000));
  const m = Math.floor(secs / 60);
  const s = secs % 60;
  return `${m}:${String(s).padStart(2, '0')}`;
}

function queueStatusLabel(status: string): { text: string; tone: string } {
  switch (status) {
    case 'active':
      return { text: 'Đang chơi', tone: 'sakura' };
    case 'pending_review':
      return { text: 'Yuna đang đắn đo', tone: 'amber' };
    case 'completed':
      return { text: 'Xong', tone: 'mint' };
    case 'skipped':
      return { text: 'Bỏ qua', tone: 'amber' };
    default:
      return { text: 'Đang chờ', tone: 'violet' };
  }
}

export function OsuGameDeckView({ token }: OsuGameDeckViewProps) {
  const [status, setStatus] = useState<OsuStatusResponse | null>(null);
  const [mindState, setMindState] = useState<MindSnapshotPayload | null>(null);
  const [selectedMode, setSelectedMode] = useState<OsuPlayMode>('headless');
  const [skillTier, setSkillTier] = useState<OsuSkillTier>('expert_7_to_8_star');
  const [humanizeEnabled, setHumanizeEnabled] = useState(true);
  const [autoPlayEnabled, setAutoPlayEnabled] = useState(false);
  const [guestConfirmed, setGuestConfirmed] = useState(false);
  const [viewerReqEnabled, setViewerReqEnabled] = useState(true);
  const [autoPickEnabled, setAutoPickEnabled] = useState(true);
  const [autoDownloadEnabled, setAutoDownloadEnabled] = useState(false);
  const [moodFilterEnabled, setMoodFilterEnabled] = useState(true);
  const [outroNotice, setOutroNotice] = useState<{
    spoken: string;
    ttsAndAgyAlive: boolean;
  } | null>(null);
  const [tiktokBridge, setTiktokBridge] = useState<TikTokBridgeStatus | null>(null);
  const [tiktokUsername, setTiktokUsername] = useState('');
  const [declinedOffer, setDeclinedOffer] = useState<{
    requester: string;
    query: string;
    decision: SongFilterDecision;
  } | null>(null);

  const [searchQuery, setSearchQuery] = useState('');
  const [includeOnline, setIncludeOnline] = useState(false);
  const [searchResults, setSearchResults] = useState<OsuCatalogEntry[]>([]);

  const [scanOpen, setScanOpen] = useState(false);
  const [scanDir, setScanDir] = useState('');

  const [chatUser, setChatUser] = useState('minh_tiktok');
  const [chatMessage, setChatMessage] = useState('!req sakura');

  const [faultMode, setFaultMode] = useState<
    'none' | 'unfocus' | 'kill_switch' | 'stale_frame' | 'emergency_stop'
  >('none');
  const [report, setReport] = useState<OsuSimulationReport | null>(null);
  const [preflight, setPreflight] = useState<OsuPreflightReport | null>(null);
  const [calib, setCalib] = useState<OsuCalibrationConfig>({
    offset_x_px: 0,
    offset_y_px: 0,
    scale_mult: 1.0,
    audio_offset_ms: 0,
  });
  const [probeResult, setProbeResult] = useState<OsuCalibrationProbeResult | null>(null);
  const [calibBusy, setCalibBusy] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{ ok: boolean; text: string } | null>(null);
  const controlsSyncedRef = useRef(false);

  const refreshAll = useCallback(
    async (
      queryOverride?: string,
      onlineOverride?: boolean,
      forceSyncControls = false,
      modeForSearch?: OsuPlayMode,
    ) => {
      const q = queryOverride !== undefined ? queryOverride : searchQuery;
      const onl = onlineOverride !== undefined ? onlineOverride : includeOnline;
      const liveOnly = (modeForSearch ?? selectedMode) === 'live';
      const [st, found, mind, ttStatus, pfRes, calRes] = await Promise.all([
        yunaApi.getOsuStatus(token).catch(() => null),
        yunaApi.searchOsuSongs(q, onl, 14, token, liveOnly).catch(() => null),
        yunaApi.getMindState(token).catch(() => null),
        yunaApi.getTikTokBridgeStatus(token).catch(() => null),
        yunaApi.getOsuPreflight(token).catch(() => null),
        !controlsSyncedRef.current ? yunaApi.getOsuCalibration(token).catch(() => null) : Promise.resolve(null),
      ]);
      if (mind) {
        setMindState(mind);
      }
      if (pfRes?.preflight) {
        setPreflight(pfRes.preflight);
      }
      if (calRes?.calibration) {
        setCalib(calRes.calibration);
      }
      if (st) {
        setStatus(st);
        if (!controlsSyncedRef.current || forceSyncControls) {
          controlsSyncedRef.current = true;
          setSelectedMode(st.play_mode);
          if (st.skill_tier) {
            setSkillTier(st.skill_tier);
          }
          if (typeof st.humanize_enabled === 'boolean') {
            setHumanizeEnabled(st.humanize_enabled);
          }
          if (typeof st.auto_play_enabled === 'boolean') {
            setAutoPlayEnabled(st.auto_play_enabled);
          }
          setGuestConfirmed(st.guest_offline_confirmed);
          setViewerReqEnabled(st.viewer_requests_enabled);
          setAutoPickEnabled(st.auto_pick_enabled);
          setAutoDownloadEnabled(st.auto_download_enabled);
          setMoodFilterEnabled(st.filter_config?.enabled ?? true);
        }
        if (st.f9_soft_stopped && st.last_outro_message) {
          setOutroNotice((prev) =>
            prev ?? { spoken: st.last_outro_message!, ttsAndAgyAlive: true },
          );
        }
        if (st.last_simulation) {
          setReport(st.last_simulation);
        }
      }
      const bridge = st?.tiktok_bridge ?? ttStatus;
      if (bridge) {
        setTiktokBridge(bridge);
        if (bridge.username) {
          setTiktokUsername((prev) => prev || `@${bridge.username!.replace(/^@+/, '')}`);
        }
      }
      if (found) {
        setSearchResults(found.results);
      }
    },
    [includeOnline, searchQuery, selectedMode, token],
  );

  useEffect(() => {
    void refreshAll('', false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token]);

  useEffect(() => {
    if (!status?.game_mode_active && !status?.live_playing && !status?.auto_play_enabled) {
      return;
    }
    const timer = window.setInterval(() => {
      void refreshAll();
    }, 3000);
    return () => window.clearInterval(timer);
  }, [refreshAll, status?.auto_play_enabled, status?.game_mode_active, status?.live_playing]);

  const buildActivatePayload = (
    overrides?: Partial<{
      active: boolean;
      mode: OsuPlayMode;
      guest_offline_confirmed: boolean;
      viewer_requests_enabled: boolean;
      auto_pick_enabled: boolean;
      auto_download_enabled: boolean;
      mood_filter_enabled: boolean;
      skill_tier: OsuSkillTier;
      humanize_enabled: boolean;
      auto_play_enabled: boolean;
    }>,
  ) => ({
    active: overrides?.active ?? status?.game_mode_active ?? false,
    mode: overrides?.mode ?? selectedMode,
    guest_offline_confirmed: overrides?.guest_offline_confirmed ?? guestConfirmed,
    viewer_requests_enabled: overrides?.viewer_requests_enabled ?? viewerReqEnabled,
    auto_pick_enabled: overrides?.auto_pick_enabled ?? autoPickEnabled,
    auto_download_enabled: overrides?.auto_download_enabled ?? autoDownloadEnabled,
    mood_filter_enabled: overrides?.mood_filter_enabled ?? moodFilterEnabled,
    skill_tier: overrides?.skill_tier ?? skillTier,
    humanize_enabled: overrides?.humanize_enabled ?? humanizeEnabled,
    auto_play_enabled: overrides?.auto_play_enabled ?? autoPlayEnabled,
  });

  const handleActivate = async () => {
    setBusy(true);
    setNotice(null);
    setOutroNotice(null);
    try {
      await yunaApi.activateOsuMode(buildActivatePayload({ active: true }), token);
      setNotice({
        ok: true,
        text:
          selectedMode === 'headless'
            ? 'Đã kích hoạt Chế độ Chơi Game (Headless Test · An toàn 0 Input OS).'
            : 'Đã kích hoạt Chế độ Live Play (Guest/Offline Confirmed).',
      });
      await refreshAll();
    } catch (err) {
      setNotice({
        ok: false,
        text: err instanceof Error ? err.message : 'Không thể kích hoạt chế độ chơi game.',
      });
    } finally {
      setBusy(false);
    }
  };

  const handleStop = async () => {
    setBusy(true);
    setNotice(null);
    try {
      await yunaApi.stopOsuSession(token);
      setNotice({ ok: true, text: 'Đã dừng game & nhả sạch toàn bộ phím Z/X.' });
      await refreshAll();
    } catch (err) {
      setNotice({ ok: false, text: err instanceof Error ? err.message : 'Lỗi dừng osu!' });
    } finally {
      setBusy(false);
    }
  };

  const handleSoftStopForOutro = async () => {
    setBusy(true);
    setNotice(null);
    try {
      const res = await yunaApi.softStopOsuForOutro(token);
      setOutroNotice({
        spoken:
          res.outro_spoken_vi ||
          'Yuna tạm cất chuột nghỉ game osu! nha mọi người, mình ngồi nói chuyện thêm chút rồi chào tạm biệt nhé!',
        ttsAndAgyAlive: res.tts_and_agy_alive,
      });
      await refreshAll();
    } catch (err) {
      setNotice({
        ok: false,
        text: err instanceof Error ? err.message : 'Không thể kích hoạt F9 nghỉ game.',
      });
    } finally {
      setBusy(false);
    }
  };

  const handleSetSkillTier = async (tier: OsuSkillTier) => {
    setSkillTier(tier);
    await yunaApi.activateOsuMode(buildActivatePayload({ skill_tier: tier }), token).catch(() => null);
    const label = SKILL_TIER_PRESETS.find((t) => t.id === tier)?.label ?? tier;
    setNotice({ ok: true, text: `Đã chọn trình độ Yuna: ${label}.` });
    await refreshAll();
  };

  const handleToggleHumanize = async (checked: boolean) => {
    setHumanizeEnabled(checked);
    await yunaApi
      .activateOsuMode(buildActivatePayload({ humanize_enabled: checked }), token)
      .catch(() => null);
    setNotice({
      ok: true,
      text: checked
        ? 'Đã bật chế độ chơi như người thật (Pass / Suýt Fail / Fail theo HP thực).'
        : 'Đã chuyển về chế độ chuẩn xác tuyệt đối (deterministic).',
    });
    await refreshAll();
  };

  const handleToggleAutoPlay = async (checked: boolean) => {
    setAutoPlayEnabled(checked);
    const shouldActivate =
      checked && (selectedMode === 'headless' || (selectedMode === 'live' && guestConfirmed));
    try {
      await yunaApi.activateOsuMode(
        buildActivatePayload({
          active: shouldActivate ? true : status?.game_mode_active ?? false,
          auto_play_enabled: checked,
        }),
        token,
      );
      setNotice({
        ok: true,
        text: checked
          ? selectedMode === 'live'
            ? 'Đã bật Auto-Play Live theo Mood — Yuna sẽ tự nạp thư viện, focus osu!lazer và bắt đầu chơi!'
            : 'Đã bật Auto-Play theo Mood (tự nối bài trong hàng chờ hoặc tự chọn bài phù hợp).'
          : 'Đã tắt Auto-Play tự động.',
      });
    } catch (err) {
      setAutoPlayEnabled(!checked);
      setNotice({
        ok: false,
        text: err instanceof Error ? err.message : 'Không thể bật Auto-Play.',
      });
    }
    await refreshAll();
  };

  const handleToggleViewerReq = async (checked: boolean) => {
    setViewerReqEnabled(checked);
    await yunaApi
      .activateOsuMode(buildActivatePayload({ viewer_requests_enabled: checked }), token)
      .catch(() => null);
    await refreshAll();
  };

  const handleToggleAutoDownload = async (checked: boolean) => {
    setAutoDownloadEnabled(checked);
    await yunaApi
      .activateOsuMode(buildActivatePayload({ auto_download_enabled: checked }), token)
      .catch(() => null);
    await refreshAll();
  };

  const handleToggleMoodFilter = async (checked: boolean) => {
    setMoodFilterEnabled(checked);
    await yunaApi
      .activateOsuMode(buildActivatePayload({ mood_filter_enabled: checked }), token)
      .catch(() => null);
    setNotice({
      ok: true,
      text: checked
        ? 'Đã bật lọc bài dài (>= 6:00) theo hàng đợi & Mood Yuna.'
        : 'Đã tạm tắt lọc bài theo Mood (nhận thẳng mọi độ dài).',
    });
    await refreshAll();
  };

  const handleConnectTikTok = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleaned = tiktokUsername.trim().replace(/^@+/, '');
    if (!cleaned) {
      setNotice({ ok: false, text: 'Vui lòng nhập @tiktok_id của kênh đang phát trực tiếp.' });
      return;
    }
    setBusy(true);
    setNotice(null);
    try {
      const res = await yunaApi.connectTikTokBridge(cleaned, token);
      const nextBridge: TikTokBridgeStatus = res.status ?? {
        running: res.running,
        username: res.username ?? cleaned,
        script_available: res.script_available ?? true,
      };
      setTiktokBridge(nextBridge);
      setNotice({
        ok: true,
        text: `Đã kết nối chat TikTok Live thật với @${nextBridge.username ?? cleaned}.`,
      });
      await refreshAll();
    } catch (err) {
      setNotice({
        ok: false,
        text: err instanceof Error ? err.message : 'Không thể kết nối cầu chat TikTok Live.',
      });
    } finally {
      setBusy(false);
    }
  };

  const handleDisconnectTikTok = async () => {
    setBusy(true);
    setNotice(null);
    try {
      const res = await yunaApi.disconnectTikTokBridge(token);
      const nextBridge: TikTokBridgeStatus = res.status ?? {
        running: res.running,
        username: res.username ?? null,
        script_available: res.script_available ?? true,
      };
      setTiktokBridge(nextBridge);
      setNotice({ ok: true, text: 'Đã ngắt kết nối chat TikTok Live.' });
      await refreshAll();
    } catch (err) {
      setNotice({
        ok: false,
        text: err instanceof Error ? err.message : 'Không thể ngắt kết nối TikTok Live.',
      });
    } finally {
      setBusy(false);
    }
  };

  const handleSetMood = async (moodId: string) => {
    setBusy(true);
    try {
      await yunaApi.setBrainMood(moodId, token);
      const label = MOOD_PRESETS.find((m) => m.id === moodId)?.label ?? moodId;
      setNotice({
        ok: true,
        text: `Đã cập nhật Mood Yuna sang "${label}" (${moodId}) — bộ lọc bài dài sẽ xét theo mood này.`,
      });
      await refreshAll();
    } catch (err) {
      setNotice({ ok: false, text: err instanceof Error ? err.message : 'Không đổi được mood Yuna.' });
    } finally {
      setBusy(false);
    }
  };

  const handleDownloadAndImport = async (opts: {
    beatmapsetId?: number;
    query?: string;
    requestId?: string;
  }) => {
    setBusy(true);
    setNotice(null);
    try {
      const res = await yunaApi.downloadOsuBeatmap(
        {
          beatmapset_id: opts.beatmapsetId,
          query: opts.query,
          request_id: opts.requestId,
          import_to_game: true,
        },
        token,
      );
      const firstTitle = res.extracted_maps[0]?.title ?? `set ${res.beatmapset_id}`;
      const importLabel =
        res.in_game_import.status === 'imported_in_game'
          ? 'Đã nạp vào osu!lazer'
          : res.in_game_import.status === 'headless_dry_run'
            ? 'Headless Dry-Run (không mở osu!.exe)'
            : res.in_game_import.status;
      setNotice({
        ok: true,
        text: `Đã tải "${firstTitle}" (.osz, ${res.extracted_maps.length} map) · ${importLabel}.`,
      });
      await refreshAll(searchQuery, false);
    } catch (err) {
      setNotice({
        ok: false,
        text: err instanceof Error ? err.message : 'Tải beatmap thất bại.',
      });
    } finally {
      setBusy(false);
    }
  };

  const handleOpenInGame = async (beatmapsetId: number) => {
    setBusy(true);
    setNotice(null);
    try {
      const res = await yunaApi.openOsuInGame({ beatmapset_id: beatmapsetId, overlay: true }, token);
      setNotice({
        ok: true,
        text:
          res.in_game_import.status === 'headless_dry_run'
            ? `Headless Dry-Run: link ${res.in_game_import.deep_link ?? ''} sẵn sàng mở trong osu!lazer (Live Mode).`
            : `Đã mở trang tải ${res.in_game_import.deep_link ?? ''} trong osu!lazer.`,
      });
    } catch (err) {
      setNotice({ ok: false, text: err instanceof Error ? err.message : 'Không mở được trong osu!.' });
    } finally {
      setBusy(false);
    }
  };

  const handleSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      const res = await yunaApi.searchOsuSongs(
        searchQuery,
        includeOnline,
        14,
        token,
        selectedMode === 'live',
      );
      setSearchResults(res.results);
      setNotice({
        ok: true,
        text: `Tìm thấy ${res.results.length} bài hát${searchQuery.trim() ? ` cho "${searchQuery.trim()}"` : ''}.`,
      });
    } catch (err) {
      setNotice({ ok: false, text: err instanceof Error ? err.message : 'Lỗi tìm kiếm bài hát.' });
    } finally {
      setBusy(false);
    }
  };

  const handleSaveCalibration = async (runProbe: boolean) => {
    setCalibBusy(true);
    setNotice(null);
    try {
      const res = await yunaApi.calibrateOsu({ ...calib, run_probe: runProbe }, token);
      setCalib(res.calibration);
      if (res.probe) {
        setProbeResult(res.probe);
        setNotice({
          ok: res.probe.ok,
          text: res.probe.message_vi,
        });
      } else {
        setNotice({
          ok: true,
          text: `Đã lưu Calibration (X:${res.calibration.offset_x_px}px, Y:${res.calibration.offset_y_px}px, Audio:${res.calibration.audio_offset_ms}ms).`,
        });
      }
    } catch (err) {
      setNotice({
        ok: false,
        text: err instanceof Error ? err.message : 'Lỗi hiệu chỉnh chuột / offset.',
      });
    } finally {
      setCalibBusy(false);
    }
  };

  const handleFixPreflightIni = async () => {
    setCalibBusy(true);
    setNotice(null);
    try {
      const res = await yunaApi.applyOsuPreflightFix(token);
      setPreflight(res.preflight);
      setNotice({
        ok: true,
        text: res.fix.message_vi,
      });
    } catch (err) {
      setNotice({
        ok: false,
        text: err instanceof Error ? err.message : 'Không thể sửa framework.ini (hãy đóng osu!lazer trước).',
      });
    } finally {
      setCalibBusy(false);
    }
  };

  const handleScanLibrary = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setNotice(null);
    try {
      const res = await yunaApi.scanOsuLibrary(scanDir, token);
      setNotice({
        ok: true,
        text: `Đã quét thư viện: +${res.newly_added} bài mới (tổng ${res.indexed_total} bài).`,
      });
      setScanOpen(false);
      await refreshAll();
    } catch (err) {
      setNotice({ ok: false, text: err instanceof Error ? err.message : 'Lỗi quét thư mục Songs.' });
    } finally {
      setBusy(false);
    }
  };

  const handleAutoPick = async (mood?: string) => {
    setBusy(true);
    setNotice(null);
    try {
      const res = await yunaApi.autoPickOsuSong(mood, token);
      setNotice({
        ok: true,
        text: `Yuna đã tự chọn bài "${res.item.matched?.title ?? res.item.raw_query}" vào hàng đợi.`,
      });
      await refreshAll();
    } catch (err) {
      setNotice({ ok: false, text: err instanceof Error ? err.message : 'Yuna chưa chọn được bài.' });
    } finally {
      setBusy(false);
    }
  };

  const handleEnqueueSong = async (song: OsuCatalogEntry) => {
    setBusy(true);
    setNotice(null);
    try {
      const res = await yunaApi.requestOsuSong(
        { requester: 'host', query: song.title, from_chat: false, include_online: false },
        token,
      );
      if (res.declined && res.decision) {
        setDeclinedOffer({ requester: 'host', query: song.title, decision: res.decision });
        setNotice({ ok: false, text: res.decision.explanation_vi });
      } else if (res.item) {
        setDeclinedOffer(null);
        const msg =
          res.decision?.verdict === 'needs_review'
            ? res.decision.explanation_vi
            : res.decision?.verdict === 'accepted_after_consideration'
              ? res.decision.explanation_vi
              : `Đã thêm "${song.title}" vào hàng đợi.`;
        setNotice({ ok: true, text: msg });
      }
      await refreshAll();
    } catch (err) {
      setNotice({ ok: false, text: err instanceof Error ? err.message : 'Không thêm được vào hàng đợi.' });
    } finally {
      setBusy(false);
    }
  };

  const handleSimulateViewerChat = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!chatMessage.trim()) return;
    setBusy(true);
    setNotice(null);
    const reqUser = chatUser.trim() || 'viewer';
    const rawMsg = chatMessage.trim();
    try {
      const res = await yunaApi.ingestStreamChat(reqUser, rawMsg, token);
      if (res.song_request_declined && res.song_filter_decision) {
        const cleanedQuery = rawMsg.replace(/^!(req|request|play|bai)\s+/i, '').trim() || rawMsg;
        setDeclinedOffer({
          requester: reqUser,
          query: cleanedQuery,
          decision: res.song_filter_decision,
        });
        setNotice({ ok: false, text: res.song_filter_decision.explanation_vi });
      } else if (res.song_request) {
        setDeclinedOffer(null);
        setNotice({
          ok: true,
          text:
            res.song_filter_decision?.verdict === 'needs_review'
              ? `@${res.song_request.requester}: ${res.song_filter_decision.explanation_vi}`
              : `Đã nhận yêu cầu từ @${res.song_request.requester}: "${res.song_request.matched?.title ?? res.song_request.raw_query}"`,
        });
      } else {
        setNotice({
          ok: false,
          text: 'Bình luận không khớp cú pháp yêu cầu (!req, !play, chơi bài...).',
        });
      }
      await refreshAll();
    } catch (err) {
      setNotice({ ok: false, text: err instanceof Error ? err.message : 'Lỗi nhận chat viewer.' });
    } finally {
      setBusy(false);
    }
  };

  const handleApproveQueue = async (id: string) => {
    setBusy(true);
    setNotice(null);
    try {
      const res = await yunaApi.approveOsuQueueItem(id, token);
      if (res.item) {
        setNotice({
          ok: true,
          text: `Host đã duyệt bài "${res.item.matched?.title ?? res.item.raw_query}" vào hàng đợi phát.`,
        });
      }
      await refreshAll();
    } catch (err) {
      setNotice({ ok: false, text: err instanceof Error ? err.message : 'Không duyệt được bài.' });
    } finally {
      setBusy(false);
    }
  };

  const handleForceAcceptDeclined = async () => {
    if (!declinedOffer) return;
    setBusy(true);
    setNotice(null);
    try {
      const res = await yunaApi.requestOsuSong(
        {
          requester: declinedOffer.requester,
          query: declinedOffer.query,
          from_chat: false,
          force_accept: true,
        },
        token,
      );
      setDeclinedOffer(null);
      if (res.item) {
        setNotice({
          ok: true,
          text: `Host đã duyệt thẳng "${res.item.matched?.title ?? res.item.raw_query}" vào hàng đợi.`,
        });
      }
      await refreshAll();
    } catch (err) {
      setNotice({ ok: false, text: err instanceof Error ? err.message : 'Không thể ép thêm bài.' });
    } finally {
      setBusy(false);
    }
  };

  const handlePlay = async (opts: {
    songId?: string;
    requestId?: string;
    nextInQueue?: boolean;
    modeOverride?: OsuPlayMode;
  }) => {
    setBusy(true);
    setNotice(null);
    const effectiveMode = opts.modeOverride ?? selectedMode;
    try {
      const res = await yunaApi.playOsuSong(
        {
          song_id: opts.songId,
          request_id: opts.requestId,
          next_in_queue: opts.nextInQueue,
          mode: effectiveMode,
          skill_tier: skillTier,
          humanize: humanizeEnabled,
          auto_focus_window: true,
          search_in_game: effectiveMode === 'live',
          background: effectiveMode === 'live',
          mood: mindState?.mood,
          social_energy: mindState?.affect.drives.social_energy,
          inject_fault: effectiveMode === 'headless' ? faultMode : 'none',
          fault_at_ms: 2000,
        },
        token,
      );
      if (res.async_job) {
        setNotice({
          ok: true,
          text: 'Yuna đang chuẩn bị vào bài trong osu!lazer. (Nhấn F9 để nghỉ game, Ctrl+Shift+Y dừng khẩn).',
        });
        await refreshAll();
        return;
      }
      if (res.report && res.played_entry) {
        setReport(res.report);
        const badge = outcomeBadge(res.report.outcome, res.report.completed);
        const { report: result, played_entry: song } = res;
        const modeText = effectiveMode === 'live' ? 'Live osu!lazer' : 'Mô phỏng';
        const stats = hasScore(result)
          ? `${result.accuracy_pct.toFixed(1)}% · ${result.max_combo}x combo · ${modeText}`
          : 'Không có dữ liệu điểm từ tosu';
        let text = `Đã ngắt khi chơi "${song.title}" · ${result.aborted_reason ?? 'stopped'}`;
        if (result.outcome === 'failed') {
          text = `Yuna bị FAIL "${song.title}" (${stats})`;
        } else if (result.completed) {
          text = hasScore(result)
            ? `Yuna chơi xong "${song.title}" [${badge.text}] (${stats})`
            : `Yuna đã chạy hết lịch nốt của "${song.title}". ${stats}.`;
        }
        setNotice({ ok: result.completed && result.outcome !== 'failed', text });
      }
      await refreshAll();
    } catch (err) {
      setNotice({ ok: false, text: err instanceof Error ? err.message : 'Không thể phát bài osu!' });
    } finally {
      setBusy(false);
    }
  };

  const handleSkipQueue = async (id: string) => {
    await yunaApi.skipOsuQueueItem(id, token);
    await refreshAll();
  };

  const handleRemoveQueue = async (id: string) => {
    await yunaApi.removeOsuQueueItem(id, token);
    await refreshAll();
  };

  const queueItems = status?.queue ?? [];

  return (
    <div className="osu-deck-shell">
      {/* Top Activation & Readiness Card */}
      <section className="panel" aria-label="Kích hoạt chơi game osu!">
        <div className="panel-header">
          <div className="panel-title-group">
            <span className="kicker">CHUẨN BỊ &amp; KÍCH HOẠT GAME · RUST DETERMINISTIC</span>
            <h2 className="panel-title" style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <Music2 size={18} color="#9CE2C1" />
              Kích Hoạt Chơi Game osu! &amp; Tự Tìm Bài
            </h2>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <span className={`tag ${status?.osu_install_detected ? 'mint' : 'amber'}`}>
              {status?.osu_install_detected ? 'osu!lazer Ready' : 'Chưa thấy osu!'}
            </span>
            <span className="tag violet">{status?.library_count ?? 0} bài trong thư viện</span>
            <span className={`tag ${status?.game_mode_active ? 'mint' : ''}`}>
              <ShieldCheck size={11} />
              {status?.game_mode_active
                ? status.play_mode === 'live'
                  ? 'LIVE ACTIVE'
                  : 'HEADLESS ACTIVE'
                : 'CHƯA KÍCH HOẠT'}
            </span>
          </div>
        </div>

        <div className="panel-body" style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          <div className="osu-activation-bar">
            <div className="osu-mode-toggle" role="group" aria-label="Chế độ chơi osu!">
              <button
                type="button"
                className={`osu-mode-pill ${selectedMode === 'headless' ? 'active' : ''}`}
                onClick={() => {
                  setSelectedMode('headless');
                  void refreshAll(searchQuery, includeOnline, false, 'headless');
                }}
              >
                Test Headless (An toàn · 0 Input OS)
              </button>
              <button
                type="button"
                className={`osu-mode-pill ${selectedMode === 'live' ? 'active' : ''}`}
                onClick={() => {
                  setSelectedMode('live');
                  void refreshAll(searchQuery, includeOnline, false, 'live');
                }}
              >
                Chơi Thật (osu!lazer Guest/Offline)
              </button>
            </div>

            <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
              {selectedMode === 'live' && (
                <label className="stage-checkbox-pill">
                  <input
                    type="checkbox"
                    checked={guestConfirmed}
                    onChange={(e) => setGuestConfirmed(e.target.checked)}
                  />
                  <span>Đã bật Guest / Offline</span>
                </label>
              )}
              <button
                type="button"
                className="btn-secondary"
                onClick={() => setScanOpen((v) => !v)}
                disabled={busy}
              >
                <FolderSearch size={14} />
                Quét Thư Mục Songs
              </button>
              <button
                type="button"
                className="btn-primary"
                onClick={() => void handleActivate()}
                disabled={busy}
              >
                <Play size={14} />
                {status?.game_mode_active ? 'Cập Nhật Chế Độ' : 'Kích Hoạt Chế Độ Chơi Game'}
              </button>
              <button
                type="button"
                className="btn-secondary"
                style={{
                  borderColor: 'rgba(122, 208, 167, 0.48)',
                  background: 'rgba(122, 208, 167, 0.12)',
                  color: '#cbffea',
                }}
                onClick={() => void handleSoftStopForOutro()}
                disabled={busy}
                title="Dừng game mềm (F9) để Yuna nghỉ chơi, trò chuyện và chào tạm biệt viewers — KHÔNG tắt AGY hay TTS"
              >
                <Coffee size={13} />
                F9 · Nghỉ Game &amp; Chào Viewers
              </button>
              <button
                type="button"
                className="icon-btn barge-in-btn"
                onClick={() => void handleStop()}
                disabled={busy}
              >
                <Square size={12} />
                Dừng &amp; Ngắt Phím (Ctrl+Shift+Y)
              </button>
            </div>
          </div>

          {/* Skill Tier, Humanize & Auto-Play Controls */}
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              gap: 10,
              flexWrap: 'wrap',
              padding: 10,
              borderRadius: 10,
              border: '1px solid var(--border-hairline)',
              background: 'var(--bg-sunken)',
            }}
            aria-label="Trình độ Yuna và tùy chọn chơi tự nhiên"
          >
            <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
              <span
                style={{
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: 5,
                  fontSize: 12.5,
                  fontWeight: 700,
                  color: 'var(--text-primary)',
                }}
              >
                <Star size={13} color="#E8BA78" />
                Trình độ Yuna:
              </span>
              <div className="osu-mode-toggle" role="group" aria-label="Chọn trình độ Yuna">
                {SKILL_TIER_PRESETS.map((tier) => (
                  <button
                    key={tier.id}
                    type="button"
                    className={`osu-mode-pill ${skillTier === tier.id ? 'active' : ''}`}
                    onClick={() => void handleSetSkillTier(tier.id)}
                    disabled={busy}
                  >
                    {tier.label}
                  </button>
                ))}
              </div>
            </div>

            <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
              <label
                className="stage-checkbox-pill"
                title="Mô phỏng độ rung tay, thể lực và thanh HP thật: có thể Pass, Suýt Fail (Clutch) hoặc Fail ở map 8★+"
              >
                <input
                  type="checkbox"
                  checked={humanizeEnabled}
                  onChange={(e) => void handleToggleHumanize(e.target.checked)}
                />
                <span>Chơi như người thật (Pass/Suýt Fail/Fail)</span>
              </label>
              <label
                className="stage-checkbox-pill"
                title="Tự động nối bài tiếp theo trong hàng đợi hoặc tự chọn bài phù hợp Mood Yuna"
              >
                <input
                  type="checkbox"
                  checked={autoPlayEnabled}
                  onChange={(e) => void handleToggleAutoPlay(e.target.checked)}
                />
                <span>Auto-Play theo Mood</span>
              </label>
              {status?.live_playing && <span className="tag sakura">ĐANG CHƠI LIVE</span>}
            </div>
          </div>

          {scanOpen && (
            <form onSubmit={handleScanLibrary} style={{ display: 'flex', gap: 8 }}>
              <input
                type="text"
                className="field-input mono"
                placeholder="Để trống để tự quét %LOCALAPPDATA%/osu!/Songs & %APPDATA%/osu/files, hoặc nhập đường dẫn..."
                value={scanDir}
                onChange={(e) => setScanDir(e.target.value)}
                aria-label="Thư mục Songs cần quét"
              />
              <button type="submit" className="btn-primary" disabled={busy}>
                Quét Ngay
              </button>
            </form>
          )}

          {outroNotice && (
            <div
              className="alert-inline mint"
              style={{ display: 'flex', flexDirection: 'column', gap: 4 }}
              role="status"
            >
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                <strong>F9 Nghỉ Game Mềm · Yuna Outro:</strong>
                <span className="tag mint">
                  {outroNotice.ttsAndAgyAlive
                    ? 'AGY Brain + TTS vẫn đang sống · Chat Viewers bình thường'
                    : 'Đã dừng game an toàn'}
                </span>
              </div>
              <span>&ldquo;{outroNotice.spoken}&rdquo;</span>
            </div>
          )}

          {status?.live_playing && (
            <div className="alert-inline mint" role="status">
              <strong>Đang chơi Live trên osu!lazer:</strong>{' '}
              {status.loaded_beatmap
                ? `${status.loaded_beatmap.artist} - ${status.loaded_beatmap.title} [${status.loaded_beatmap.version}]`
                : 'Đang nạp bài...'}
              {' · '}Bấm <strong>F9</strong> bất kỳ lúc nào để nghỉ game mềm &amp; chào viewers.
            </div>
          )}

          {status?.last_error && (
            <div className="alert-inline" role="status">
              {status.last_error}
            </div>
          )}

          {notice && <div className={`alert-inline ${notice.ok ? 'mint' : ''}`}>{notice.text}</div>}
        </div>
      </section>

      {/* Main 2-Column Workspace */}
      <div className="osu-deck-layout">
        {/* Left: Song Search + Viewer Request Queue */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
          {/* Song Search & Auto-Pick */}
          <section className="panel" aria-label="Tìm bài hát và Yuna tự chọn">
            <div className="panel-header">
              <div className="panel-title-group">
                <span className="kicker">TÌM KIẾM THƯ VIỆN &amp; MIRROR ONLINE</span>
                <h2 className="panel-title" style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <Search size={16} color="#B79EEB" />
                  Tìm Bài Hát &amp; Yuna Tự Chọn
                </h2>
              </div>
              <button
                type="button"
                className="btn-primary"
                style={{ padding: '7px 13px', fontSize: 12.5 }}
                onClick={() => void handleAutoPick()}
                disabled={busy}
              >
                <Sparkles size={14} />
                Yuna Tự Chọn Bài
              </button>
            </div>

            <div className="panel-body" style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
              <form onSubmit={handleSearch} style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                <input
                  type="text"
                  className="field-input"
                  style={{ flex: '1 1 220px' }}
                  placeholder="Tìm bài theo tên, nghệ sĩ, độ khó (vd: sakura, midnight, jump)..."
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  aria-label="Tìm kiếm bài hát osu!"
                />
                <label className="stage-checkbox-pill" title="Tìm thêm beatmap từ mirror catboy.best">
                  <input
                    type="checkbox"
                    checked={includeOnline}
                    onChange={(e) => setIncludeOnline(e.target.checked)}
                  />
                  <span>Tìm Online</span>
                </label>
                <button type="submit" className="btn-secondary" disabled={busy}>
                  <Search size={13} />
                  Tìm
                </button>
              </form>

              <div className="song-list">
                {searchResults.length === 0 ? (
                  <div className="empty-state">
                    Không tìm thấy bài phù hợp trong thư viện cục bộ. Thử từ khóa khác hoặc bật{' '}
                    <strong>Tìm Online</strong>.
                  </div>
                ) : (
                  searchResults.map((song) => {
                    const src = sourceLabel(song.source);
                    const starText = formatStarRating(song.star_rating);
                    return (
                      <div key={song.id} className="song-row">
                        <div style={{ minWidth: 0, display: 'flex', flexDirection: 'column', gap: 4 }}>
                          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                            <strong style={{ fontSize: 13.5, color: 'var(--text-primary)' }}>
                              {song.artist} - {song.title} [{song.version}]
                            </strong>
                            {starText && (
                              <span className="tag amber" title="Độ khó ước lượng (Star Rating)">
                                <Star size={10} />
                                {starText}
                              </span>
                            )}
                            <span className={`tag ${src.tone}`}>{src.text}</span>
                          </div>
                          <div className="mono" style={{ fontSize: 11.5, color: 'var(--text-secondary)' }}>
                            CS {song.cs} · AR {song.ar} · OD {song.od} ·{' '}
                            {(song.duration_ms / 1000).toFixed(1)}s
                            {song.total_objects > 0
                              ? ` · ${song.circles}C/${song.sliders}S/${song.spinners}Sp`
                              : ''}
                          </div>
                        </div>
                        <div style={{ display: 'flex', gap: 6, flexShrink: 0 }}>
                          {song.source === 'online_mirror' ? (
                            <>
                              <button
                                type="button"
                                className="btn-primary"
                                style={{ padding: '6px 11px', fontSize: 12 }}
                                onClick={() =>
                                  void handleDownloadAndImport({
                                    beatmapsetId: song.beatmapset_id ?? undefined,
                                    query: song.title,
                                  })
                                }
                                disabled={busy || !song.beatmapset_id}
                              >
                                <Download size={12} />
                                Tải &amp; Nạp Game
                              </button>
                              {song.beatmapset_id && (
                                <button
                                  type="button"
                                  className="icon-btn"
                                  onClick={() => void handleOpenInGame(song.beatmapset_id!)}
                                  disabled={busy}
                                  title="Mở trang tải beatmap ngay bên trong osu!lazer"
                                >
                                  <ExternalLink size={12} />
                                  Mở trong osu!
                                </button>
                              )}
                            </>
                          ) : (
                            <>
                              <button
                                type="button"
                                className="btn-secondary"
                                style={{ padding: '6px 10px', fontSize: 12 }}
                                onClick={() => void handleEnqueueSong(song)}
                                disabled={busy}
                              >
                                <Plus size={13} />
                                Hàng Đợi
                              </button>
                              <button
                                type="button"
                                className="btn-primary"
                                style={{ padding: '6px 11px', fontSize: 12 }}
                                onClick={() => void handlePlay({ songId: song.id })}
                                disabled={busy}
                                title={
                                  selectedMode === 'live'
                                    ? 'Chơi bài này trực tiếp trên osu!lazer (Live Mode)'
                                    : 'Chạy bài này ở chế độ Headless'
                                }
                              >
                                <Play size={12} />
                                Chơi
                              </button>
                            </>
                          )}
                        </div>
                      </div>
                    );
                  })
                )}
              </div>
            </div>
          </section>

          {/* Viewer Request Queue */}
          <section className="panel" aria-label="Hàng đợi yêu cầu của Viewers">
            <div className="panel-header">
              <div className="panel-title-group">
                <span className="kicker">TIKTOK CHAT AUTO-CAPTURE · !REQ / !PLAY / CHƠI BÀI</span>
                <h2 className="panel-title" style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <ListMusic size={16} color="#D99BBE" />
                  Hàng Đợi Yêu Cầu Viewers ({status?.queue_pending ?? 0} đang chờ)
                </h2>
              </div>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                <label className="stage-checkbox-pill">
                  <input
                    type="checkbox"
                    checked={viewerReqEnabled}
                    onChange={(e) => void handleToggleViewerReq(e.target.checked)}
                  />
                  <span>Tự nhận !req</span>
                </label>
                <label
                  className="stage-checkbox-pill"
                  title="Tự tải .osz từ mirror nếu bài viewer yêu cầu chưa có trong máy"
                >
                  <input
                    type="checkbox"
                    checked={autoDownloadEnabled}
                    onChange={(e) => void handleToggleAutoDownload(e.target.checked)}
                  />
                  <span>Tự tải beatmap mới</span>
                </label>
                <button
                  type="button"
                  className="btn-primary"
                  style={{ padding: '7px 13px', fontSize: 12.5 }}
                  onClick={() => void handlePlay({ nextInQueue: true })}
                  disabled={busy}
                >
                  <Play size={13} />
                  Chơi Bài Tiếp Theo
                </button>
              </div>
            </div>

            <div className="panel-body" style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
              {/* Real TikTok Live Chat Bridge Bar */}
              <form
                onSubmit={handleConnectTikTok}
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  gap: 8,
                  flexWrap: 'wrap',
                  padding: 10,
                  borderRadius: 10,
                  border: '1px solid var(--border-hairline)',
                  background: 'var(--bg-sunken)',
                }}
                aria-label="Kết nối chat TikTok Live thật"
              >
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                  <Radio size={14} color={tiktokBridge?.running ? '#9CE2C1' : '#D99BBE'} />
                  <strong style={{ fontSize: 12.5, color: 'var(--text-primary)' }}>
                    Kết Nối Chat TikTok Live Thật
                  </strong>
                  <span
                    className={`tag ${
                      tiktokBridge?.running
                        ? 'mint'
                        : tiktokBridge && !tiktokBridge.script_available
                          ? 'amber'
                          : ''
                    }`}
                  >
                    {tiktokBridge?.running ? (
                      <>
                        <Wifi size={10} />
                        LIVE · @{tiktokBridge.username}
                      </>
                    ) : tiktokBridge && !tiktokBridge.script_available ? (
                      'Chưa thấy bridge script'
                    ) : (
                      <>
                        <WifiOff size={10} />
                        Chưa kết nối
                      </>
                    )}
                  </span>
                </div>

                <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap', flex: '1 1 260px', justifyContent: 'flex-end' }}>
                  <input
                    type="text"
                    className="field-input mono"
                    style={{ maxWidth: 210, padding: '6px 10px', fontSize: 12 }}
                    value={tiktokUsername}
                    onChange={(e) => setTiktokUsername(e.target.value)}
                    placeholder="@tiktok_id"
                    aria-label="TikTok ID kênh livestream"
                    disabled={busy || tiktokBridge?.running}
                  />
                  {tiktokBridge?.running ? (
                    <button
                      type="button"
                      className="icon-btn barge-in-btn"
                      onClick={() => void handleDisconnectTikTok()}
                      disabled={busy}
                    >
                      <WifiOff size={12} />
                      Ngắt kết nối
                    </button>
                  ) : (
                    <button
                      type="submit"
                      className="btn-primary"
                      style={{ padding: '6px 12px', fontSize: 12 }}
                      disabled={busy || !tiktokUsername.trim()}
                    >
                      <Wifi size={12} />
                      Kết nối TikTok
                    </button>
                  )}
                </div>
              </form>

              {/* Mood & Queue Duration Filter Strip */}
              <div
                style={{
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 8,
                  padding: 10,
                  borderRadius: 10,
                  border: '1px solid var(--border-hairline)',
                  background: 'var(--bg-sunken)',
                }}
                aria-label="Bộ lọc bài theo Mood Yuna"
              >
                <div
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    gap: 8,
                    flexWrap: 'wrap',
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                    <HeartPulse size={14} color="#D99BBE" />
                    <strong style={{ fontSize: 12.5, color: 'var(--text-primary)' }}>
                      Bộ lọc bài dài theo Mood Yuna
                    </strong>
                    <span className="tag sakura">
                      Mood: {MOOD_PRESETS.find((m) => m.id === (mindState?.mood ?? 'neutral'))?.label ?? mindState?.mood ?? 'Bình thường'}
                    </span>
                    <span className="tag mint">
                      Pin xã giao: {Math.round((mindState?.affect.drives.social_energy ?? 0.75) * 100)}%
                    </span>
                  </div>
                  <label
                    className="stage-checkbox-pill"
                    title="≤ 5:00 nhận luôn · ≥ 6:00 xét hàng đợi (< 3) và Mood Yuna"
                  >
                    <input
                      type="checkbox"
                      checked={moodFilterEnabled}
                      onChange={(e) => void handleToggleMoodFilter(e.target.checked)}
                    />
                    <span>Lọc theo Mood</span>
                  </label>
                </div>

                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
                  <div className="osu-mode-toggle" role="group" aria-label="Chọn nhanh Mood Yuna">
                    {MOOD_PRESETS.map((m) => (
                      <button
                        key={m.id}
                        type="button"
                        className={`osu-mode-pill ${(mindState?.mood ?? 'neutral') === m.id ? 'active' : ''}`}
                        onClick={() => void handleSetMood(m.id)}
                        disabled={busy}
                      >
                        {m.label}
                      </button>
                    ))}
                  </div>
                  <span className="mono" style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                    ≤ 5:00 nhận luôn · ≥ 6:00 xét hàng chờ (&lt; 3) + Mood
                  </span>
                </div>
              </div>

              {declinedOffer && (
                <div
                  className="alert-inline"
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    gap: 10,
                    flexWrap: 'wrap',
                  }}
                >
                  <span>{declinedOffer.decision.explanation_vi}</span>
                  <button
                    type="button"
                    className="btn-secondary"
                    style={{ padding: '5px 10px', fontSize: 11.5 }}
                    onClick={() => void handleForceAcceptDeclined()}
                    disabled={busy}
                  >
                    <CheckCircle2 size={12} />
                    Vẫn thêm (Host duyệt)
                  </button>
                </div>
              )}

              <form
                onSubmit={handleSimulateViewerChat}
                style={{
                  display: 'flex',
                  gap: 8,
                  flexWrap: 'wrap',
                  padding: 10,
                  borderRadius: 10,
                  border: '1px solid var(--border-hairline)',
                  background: 'var(--bg-sunken)',
                }}
              >
                <input
                  type="text"
                  className="field-input mono"
                  style={{ width: 150 }}
                  value={chatUser}
                  onChange={(e) => setChatUser(e.target.value)}
                  placeholder="@viewer"
                  aria-label="Tên viewer gửi request"
                />
                <input
                  type="text"
                  className="field-input"
                  style={{ flex: '1 1 200px' }}
                  value={chatMessage}
                  onChange={(e) => setChatMessage(e.target.value)}
                  placeholder="Tin nhắn chat (vd: !req sakura, chơi bài midnight đi)"
                  aria-label="Nội dung bình luận viewer"
                />
                <button type="submit" className="btn-secondary" disabled={busy}>
                  <MessageCircle size={13} />
                  Gửi Request
                </button>
              </form>

              <div className="song-list">
                {queueItems.length === 0 ? (
                  <div className="empty-state">
                    Hàng đợi đang trống. Viewers chỉ cần gõ <code>!req sakura</code> hoặc bấm{' '}
                    <strong>Yuna Tự Chọn Bài</strong> ở trên.
                  </div>
                ) : (
                  queueItems.map((item, idx) => {
                    const badge = queueStatusLabel(item.status);
                    const durationText = item.matched?.duration_ms
                      ? formatDurationMmSs(item.matched.duration_ms)
                      : null;
                    const starText = formatStarRating(item.matched?.star_rating);
                    return (
                      <div key={item.id} className="queue-row">
                        <div style={{ minWidth: 0, display: 'flex', flexDirection: 'column', gap: 3 }}>
                          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                            <span className="mono" style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                              #{idx + 1}
                            </span>
                            <span className="tag sky">@{item.requester}</span>
                            <strong style={{ fontSize: 13, color: 'var(--text-primary)' }}>
                              {item.matched ? item.matched.title : item.raw_query}
                            </strong>
                            {starText && (
                              <span className="tag amber" title="Độ khó ước lượng (Star Rating)">
                                <Star size={10} />
                                {starText}
                              </span>
                            )}
                            {durationText && (
                              <span className="mono" style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                                ({durationText})
                              </span>
                            )}
                            <span className={`tag ${badge.tone}`}>{badge.text}</span>
                          </div>
                          <span className="mono" style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                            query: &quot;{item.raw_query}&quot;
                            {item.matched ? ` · matched ${item.matched.artist} [${item.matched.version}]` : ' · chưa khớp thư viện cục bộ'}
                          </span>
                          {item.filter_decision &&
                            (item.status === 'pending_review' ||
                              item.filter_decision.verdict === 'accepted_after_consideration') && (
                              <span style={{ fontSize: 11.5, color: 'var(--text-secondary)' }}>
                                {item.filter_decision.explanation_vi}
                              </span>
                            )}
                        </div>
                        <div style={{ display: 'flex', gap: 6, flexShrink: 0 }}>
                          {item.status === 'pending_review' && (
                            <button
                              type="button"
                              className="btn-primary"
                              style={{ padding: '5px 10px', fontSize: 11.5 }}
                              onClick={() => void handleApproveQueue(item.id)}
                              disabled={busy}
                              title="Duyệt bài dài để đưa vào hàng chờ phát"
                            >
                              <CheckCircle2 size={11} />
                              Duyệt Chơi
                            </button>
                          )}
                          {item.status === 'queued' && (
                            <>
                              {(!item.matched || item.matched.source === 'online_mirror') && (
                                <button
                                  type="button"
                                  className="btn-secondary"
                                  style={{ padding: '5px 10px', fontSize: 11.5 }}
                                  onClick={() =>
                                    void handleDownloadAndImport({
                                      beatmapsetId: item.matched?.beatmapset_id ?? undefined,
                                      query: item.raw_query,
                                      requestId: item.id,
                                    })
                                  }
                                  disabled={busy}
                                >
                                  <Download size={11} />
                                  Tải &amp; Nạp
                                </button>
                              )}
                              <button
                                type="button"
                                className="btn-primary"
                                style={{ padding: '5px 10px', fontSize: 11.5 }}
                                onClick={() => void handlePlay({ requestId: item.id })}
                                disabled={busy || !item.matched || item.matched.source === 'online_mirror'}
                              >
                                <Play size={11} />
                                Chơi
                              </button>
                              <button
                                type="button"
                                className="icon-btn"
                                onClick={() => void handleSkipQueue(item.id)}
                                title="Bỏ qua"
                              >
                                <SkipForward size={12} />
                              </button>
                            </>
                          )}
                          <button
                            type="button"
                            className="icon-btn"
                            onClick={() => void handleRemoveQueue(item.id)}
                            title="Xóa khỏi hàng đợi"
                          >
                            <Trash2 size={12} />
                          </button>
                        </div>
                      </div>
                    );
                  })
                )}
              </div>
            </div>
          </section>
        </div>

        {/* Right: Active Beatmap Telemetry & Yuna Cloud Brain Commentary */}
        <section className="panel" aria-label="Kết quả chơi và tóm tắt gửi Yuna Brain">
          <div className="panel-header">
            <div className="panel-title-group">
              <span className="kicker">GAMEPLAY TELEMETRY &amp; GUARD AUDIT</span>
              <h2 className="panel-title">Kết Quả &amp; Phản Ứng Yuna</h2>
            </div>
            <button type="button" className="icon-btn" onClick={() => void refreshAll()}>
              <RefreshCw size={12} />
              Làm mới
            </button>
          </div>

          <div className="panel-body" style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
            <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
              <select
                className="field-select"
                style={{ flex: '1 1 180px' }}
                aria-label="Kịch bản kiểm tra lỗi an toàn"
                value={faultMode}
                onChange={(e) =>
                  setFaultMode(
                    e.target.value as
                      | 'none'
                      | 'unfocus'
                      | 'kill_switch'
                      | 'stale_frame'
                      | 'emergency_stop',
                  )
                }
              >
                <option value="none">Headless: Clean Full Run</option>
                <option value="unfocus">Fault Test: Mất focus cửa sổ</option>
                <option value="kill_switch">Fault Test: Bật Kill-Switch</option>
                <option value="stale_frame">Fault Test: Frame trễ (&gt;30ms)</option>
                <option value="emergency_stop">Fault Test: Phím khẩn F9/Esc</option>
              </select>
              <button
                type="button"
                className="btn-secondary"
                onClick={() => void handlePlay({ nextInQueue: true, modeOverride: 'headless' })}
                disabled={busy}
              >
                <Play size={13} />
                Chạy Test Headless
              </button>
            </div>

            {report ? (
              <>
                {(() => {
                  const outcome = report.completed && !hasScore(report)
                    ? { text: 'Đã chạy hết lịch nốt', tone: 'sky' }
                    : outcomeBadge(report.outcome, report.completed);
                  const reportStar = formatStarRating(
                    report.star_rating ?? report.beatmap.star_rating,
                  );
                  const minHpText =
                    typeof report.min_hp_pct === 'number' && Number.isFinite(report.min_hp_pct)
                      ? `${report.min_hp_pct.toFixed(0)}%`
                      : null;
                  const finalHpText =
                    typeof report.final_hp_pct === 'number' && Number.isFinite(report.final_hp_pct)
                      ? `${report.final_hp_pct.toFixed(0)}%`
                      : null;
                  return (
                    <div
                      style={{
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'space-between',
                        gap: 8,
                        flexWrap: 'wrap',
                        padding: '9px 12px',
                        borderRadius: 10,
                        border: '1px solid var(--border-hairline)',
                        background: 'var(--bg-sunken)',
                      }}
                    >
                      <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                        <span className={`tag ${outcome.tone}`} style={{ fontWeight: 700 }}>
                          {outcome.text}
                        </span>
                        {reportStar && (
                          <span className="tag amber">
                            <Star size={10} />
                            {reportStar}
                          </span>
                        )}
                      </div>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                        {hasScore(report) && minHpText && (
                          <span
                            className={`tag ${
                              (report.min_hp_pct ?? 100) < 20 ? 'sakura' : 'mint'
                            }`}
                          >
                            Min HP: {minHpText}
                          </span>
                        )}
                        {hasScore(report) && finalHpText && (
                          <span className="tag sky">Final HP: {finalHpText}</span>
                        )}
                      </div>
                    </div>
                  );
                })()}

                {report.aborted_reason && <div role="status">{report.aborted_reason}</div>}
                <div className="telemetry-kv">
                  {hasScore(report) ? (
                    <>
                      <div className="kv-cell">
                        <span className="flag-label">Accuracy / Trạng thái</span>
                        <span className="flag-val">
                          {report.accuracy_pct.toFixed(1)}% ·{' '}
                          {outcomeBadge(report.outcome, report.completed).text}
                        </span>
                      </div>
                      <div className="kv-cell">
                        <span className="flag-label">Max Combo / Score</span>
                        <span className="flag-val">
                          {report.max_combo}x · {report.score.toLocaleString()}
                        </span>
                      </div>
                      <div className="kv-cell">
                        <span className="flag-label">Judgements (300/100/50/X)</span>
                        <span className="flag-val">
                          {report.hits_300} / {report.hits_100} / {report.hits_50} / {report.misses}
                        </span>
                      </div>
                    </>
                  ) : (
                    <div className="kv-cell">Không có dữ liệu điểm từ tosu.</div>
                  )}
                  <div className="kv-cell">
                    <span className="flag-label">Cursor / Phím Z-X</span>
                    <span className="flag-val">
                      {report.cursor_moves} moves · {report.key_presses}/{report.key_releases} keys
                    </span>
                  </div>
                </div>

                <div className="thought-tags">
                  <span className={`tag ${report.safety_audit.zero_real_os_input ? 'mint' : 'amber'}`}>
                    {report.safety_audit.zero_real_os_input ? 'Mô phỏng' : 'Điều khiển trực tiếp'}
                  </span>
                  <span className={`tag ${report.safety_audit.cursor_within_viewport ? 'mint' : 'amber'}`}>
                    Viewport Clamped: {report.safety_audit.cursor_within_viewport ? 'OK' : 'FAIL'}
                  </span>
                  <span className={`tag ${report.safety_audit.keys_released_on_exit ? 'mint' : 'amber'}`}>
                    Keys Released: {report.safety_audit.keys_released_on_exit ? 'OK' : 'FAIL'}
                  </span>
                </div>
              </>
            ) : (
              <div className="empty-state">
                Chưa có lượt chạy nào trong phiên này. Bấm <strong>Chơi Bài Tiếp Theo</strong> hoặc{' '}
                <strong>Chạy Test Headless</strong>.
              </div>
            )}

            <div>
              <div className="gauge-group-title">
                Sự kiện tóm tắt &rarr; Não Yuna ({status?.recent_brain_events.length ?? 0})
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 6, maxHeight: 220, overflowY: 'auto' }}>
                {(status?.recent_brain_events ?? []).length === 0 ? (
                  <div className="empty-state">Các sự kiện MapStarted / Combo / MapFinished sẽ hiện ở đây.</div>
                ) : (
                  [...(status?.recent_brain_events ?? [])].reverse().map((prompt, idx) => (
                    <div
                      key={`${idx}-${prompt.slice(0, 20)}`}
                      className="mono"
                      style={{
                        fontSize: 11.5,
                        padding: '7px 10px',
                        borderRadius: 8,
                        background: 'var(--bg-sunken)',
                        border: '1px solid var(--border-hairline)',
                        color: 'var(--text-secondary)',
                      }}
                    >
                      {prompt}
                    </div>
                  ))
                )}
              </div>
            </div>
          </div>
        </section>
      </div>

      {/* Preflight Diagnostics & 4-Corner Live Cursor Calibration */}
      <section className="panel" aria-label="Kiểm tra cấu hình và hiệu chỉnh chuột osu!lazer">
        <div className="panel-header">
          <div className="panel-title-group">
            <span className="kicker">PREFLIGHT &amp; HARDWARE CURSOR CALIBRATION</span>
            <h2 className="panel-title" style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <Crosshair size={16} color="#B79EEB" />
              Căn Chỉnh Chuột 4 Góc &amp; Offset Nhịp osu!lazer
            </h2>
          </div>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <span className={`tag ${preflight?.tosu_connected ? 'mint' : 'sky'}`}>
              Sync: {preflight?.tosu_connected ? 'tosu · đồng hồ nhạc' : 'Ước lượng theo cửa sổ'}
            </span>
            <span className={`tag ${preflight?.raw_input_enabled ? 'amber' : 'mint'}`}>
              RawInput: {preflight?.raw_input_enabled === true ? 'BẬT (Nên tắt)' : preflight?.raw_input_enabled === false ? 'TẮT (Chuẩn)' : 'Chưa rõ'}
            </span>
            <span className="tag violet">
              Window: {preflight?.window_mode ?? 'Borderless'}
            </span>
          </div>
        </div>
        <div className="panel-body" style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          <div className="field-note">
            Audio Offset dương để bấm muộn hơn, âm để bấm sớm hơn. Thử chỉnh từng 5 ms.{' '}
            {preflight && !preflight.tosu_connected && 'Khi tự chọn bài, bật Yuna trước khi vào bài và đừng bỏ qua đoạn mở đầu.'}
          </div>
          <div className="calib-grid">
            <label className="go-live-field">
              <span>Audio Offset (ms)</span>
              <input
                type="number"
                className="field-input"
                min={-400}
                max={400}
                value={calib.audio_offset_ms}
                onChange={(e) =>
                  setCalib((c) => ({ ...c, audio_offset_ms: Number(e.target.value) || 0 }))
                }
              />
            </label>
            <label className="go-live-field">
              <span>Lệch X (px)</span>
              <input
                type="number"
                className="field-input"
                min={-200}
                max={200}
                value={calib.offset_x_px}
                onChange={(e) =>
                  setCalib((c) => ({ ...c, offset_x_px: Number(e.target.value) || 0 }))
                }
              />
            </label>
            <label className="go-live-field">
              <span>Lệch Y (px)</span>
              <input
                type="number"
                className="field-input"
                min={-200}
                max={200}
                value={calib.offset_y_px}
                onChange={(e) =>
                  setCalib((c) => ({ ...c, offset_y_px: Number(e.target.value) || 0 }))
                }
              />
            </label>
            <label className="go-live-field">
              <span>Scale (0.75–1.25)</span>
              <input
                type="number"
                step="0.01"
                min={0.75}
                max={1.25}
                className="field-input"
                value={calib.scale_mult}
                onChange={(e) =>
                  setCalib((c) => ({ ...c, scale_mult: Number(e.target.value) || 1.0 }))
                }
              />
            </label>
          </div>

          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
            <button
              type="button"
              className="btn-primary"
              style={{ padding: '7px 14px', fontSize: 12.5 }}
              onClick={() => void handleSaveCalibration(true)}
              disabled={calibBusy}
            >
              <Crosshair size={14} />
              {calibBusy ? 'Đang đo chuột...' : 'Test Chuột 4 Góc (Live)'}
            </button>
            <button
              type="button"
              className="btn-secondary"
              style={{ padding: '7px 13px', fontSize: 12.5 }}
              onClick={() => void handleSaveCalibration(false)}
              disabled={calibBusy}
            >
              Lưu Offset
            </button>
            {preflight?.issues.some((i) => i.auto_fixable) && (
              <button
                type="button"
                className="btn-secondary"
                style={{ padding: '7px 13px', fontSize: 12.5 }}
                onClick={() => void handleFixPreflightIni()}
                disabled={calibBusy}
              >
                <Wrench size={14} />
                Tự chỉnh tối ưu framework.ini (Borderless + RawInput=0)
              </button>
            )}
          </div>

          {probeResult && (
            <div className={`go-live-feedback ${probeResult.ok ? 'ok' : 'err'}`}>
              <strong>{probeResult.message_vi}</strong> (sai số tối đa: {probeResult.max_error_px.toFixed(1)}px · viewport {probeResult.viewport[2]}x{probeResult.viewport[3]})
            </div>
          )}
        </div>
      </section>
    </div>
  );
}
