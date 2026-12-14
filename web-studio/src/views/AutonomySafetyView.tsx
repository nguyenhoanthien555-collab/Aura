import { useState } from 'react';
import { yunaApi } from '../api/client';
import type { AutonomyLevel } from '../types/yuna';

interface AutonomySafetyViewProps {
  currentLevel: AutonomyLevel;
  token: string;
  onLevelChanged: (level: AutonomyLevel) => void;
}

const levels = {
  L0: ['Chỉ quan sát', 'Không tự nói hay chạy công cụ.'],
  L1: ['Đồng hành', 'Có thể chủ động nói và dùng công cụ chỉ đọc.'],
  L2: ['Hỗ trợ', 'Yêu cầu xác nhận trước khi thực hiện thao tác nhạy cảm.'],
  L3: ['Tin cậy', 'Tự thực hiện thao tác nhạy cảm được phép. Chặn thao tác nguy hiểm.'],
  L4: ['Tự chủ cao', 'Tự dùng các công cụ được phép. Thao tác nguy hiểm cần xác nhận.'],
} satisfies Record<AutonomyLevel, string[]>;

export function AutonomySafetyView({ currentLevel, token, onLevelChanged }: AutonomySafetyViewProps) {
  const [level, setLevel] = useState(currentLevel);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function apply() {
    setBusy(true);
    setError('');
    try {
      const result = await yunaApi.setAutonomyLevel(level, token);
      onLevelChanged(result.autonomy_level);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Không đổi được mức tự chủ.');
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <div className="access-settings">
        <label>Mức tự chủ của Yuna
          <select className="field-select" value={level} disabled={busy}
            onChange={(e) => setLevel(e.target.value as AutonomyLevel)}>
            {Object.entries(levels).map(([id, [name]]) => <option key={id} value={id}>{id} · {name}</option>)}
          </select>
        </label>
        <button type="button" className="btn-secondary" disabled={busy || level === currentLevel}
          onClick={() => void apply()}>Áp dụng</button>
      </div>
      <small>{levels[level][1]}</small>
      {error && <div role="alert">{error}</div>}
    </>
  );
}
