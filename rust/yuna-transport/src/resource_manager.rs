use std::{
    fmt,
    process::Command,
    sync::{Arc, Mutex},
};

use serde::{Deserialize, Serialize};

#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

#[derive(Clone, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct HardwareSnapshot {
    pub free_ram_mb: u64,
    pub total_ram_mb: u64,
    pub free_vram_mb: Option<u64>,
    pub total_vram_mb: Option<u64>,
}

pub trait HardwareProbe: Send + Sync + 'static {
    fn snapshot(&self) -> HardwareSnapshot;
}

/// Safe, `unsafe`-free system probe reading RAM and NVIDIA GPU VRAM via OS utilities.
#[derive(Debug, Default)]
pub struct SystemHardwareProbe;

impl SystemHardwareProbe {
    pub fn new() -> Self {
        Self
    }
}

impl HardwareProbe for SystemHardwareProbe {
    fn snapshot(&self) -> HardwareSnapshot {
        let (free_ram_mb, total_ram_mb) = query_system_ram_mb();
        let (free_vram_mb, total_vram_mb) = query_nvidia_vram_mb();
        HardwareSnapshot {
            free_ram_mb,
            total_ram_mb,
            free_vram_mb,
            total_vram_mb,
        }
    }
}

/// Deterministic hardware probe for unit and integration tests.
#[derive(Clone, Debug)]
pub struct MockHardwareProbe {
    snapshot: Arc<Mutex<HardwareSnapshot>>,
}

impl MockHardwareProbe {
    pub fn new(snapshot: HardwareSnapshot) -> Self {
        Self {
            snapshot: Arc::new(Mutex::new(snapshot)),
        }
    }

    pub fn set_snapshot(&self, snapshot: HardwareSnapshot) {
        if let Ok(mut guard) = self.snapshot.lock() {
            *guard = snapshot;
        }
    }

    pub fn set_free_vram_mb(&self, free_vram_mb: Option<u64>) {
        if let Ok(mut guard) = self.snapshot.lock() {
            guard.free_vram_mb = free_vram_mb;
        }
    }

    pub fn set_free_ram_mb(&self, free_ram_mb: u64) {
        if let Ok(mut guard) = self.snapshot.lock() {
            guard.free_ram_mb = free_ram_mb;
        }
    }
}

impl HardwareProbe for MockHardwareProbe {
    fn snapshot(&self) -> HardwareSnapshot {
        self.snapshot
            .lock()
            .map(|g| g.clone())
            .unwrap_or_default()
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum ResourceBudgetError {
    InsufficientRam { required_mb: u64, free_mb: u64 },
    InsufficientVram { required_mb: u64, free_mb: u64 },
    VramUnavailable { required_mb: u64 },
}

impl fmt::Display for ResourceBudgetError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::InsufficientRam {
                required_mb,
                free_mb,
            } => write!(
                f,
                "insufficient free RAM: need {required_mb} MiB, have {free_mb} MiB"
            ),
            Self::InsufficientVram {
                required_mb,
                free_mb,
            } => write!(
                f,
                "insufficient free VRAM: need {required_mb} MiB, have {free_mb} MiB"
            ),
            Self::VramUnavailable { required_mb } => {
                write!(f, "GPU VRAM unavailable (need {required_mb} MiB)")
            }
        }
    }
}

impl std::error::Error for ResourceBudgetError {}

/// Coordinates RAM/VRAM preflight checks and post-unload VRAM reclamation verification.
#[derive(Clone)]
pub struct ResourceManager {
    probe: Arc<dyn HardwareProbe>,
}

impl Default for ResourceManager {
    fn default() -> Self {
        Self::system()
    }
}

impl ResourceManager {
    pub fn new(probe: Arc<dyn HardwareProbe>) -> Self {
        Self { probe }
    }

    pub fn system() -> Self {
        Self::new(Arc::new(SystemHardwareProbe::new()))
    }

    pub fn snapshot(&self) -> HardwareSnapshot {
        self.probe.snapshot()
    }

    pub fn check_budget(
        &self,
        min_ram_mb: u64,
        min_vram_mb: u64,
    ) -> Result<HardwareSnapshot, ResourceBudgetError> {
        let snap = self.probe.snapshot();
        if snap.free_ram_mb < min_ram_mb {
            return Err(ResourceBudgetError::InsufficientRam {
                required_mb: min_ram_mb,
                free_mb: snap.free_ram_mb,
            });
        }
        if min_vram_mb > 0 {
            match snap.free_vram_mb {
                Some(free_vram) if free_vram >= min_vram_mb => {}
                Some(free_vram) => {
                    return Err(ResourceBudgetError::InsufficientVram {
                        required_mb: min_vram_mb,
                        free_mb: free_vram,
                    });
                }
                None => {
                    return Err(ResourceBudgetError::VramUnavailable {
                        required_mb: min_vram_mb,
                    });
                }
            }
        }
        Ok(snap)
    }

    pub fn verify_vram_released(
        &self,
        baseline_free_mb: Option<u64>,
        tolerance_mb: u64,
    ) -> bool {
        let Some(baseline) = baseline_free_mb else {
            return true;
        };
        let Some(current_free) = self.probe.snapshot().free_vram_mb else {
            return false;
        };
        current_free.saturating_add(tolerance_mb) >= baseline
    }
}

fn configure_hidden(cmd: &mut Command) {
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(CREATE_NO_WINDOW);
    }
    #[cfg(not(windows))]
    let _ = cmd;
}

fn query_nvidia_vram_mb() -> (Option<u64>, Option<u64>) {
    let mut cmd = Command::new("nvidia-smi");
    cmd.args([
        "--query-gpu=memory.free,memory.total",
        "--format=csv,noheader,nounits",
    ]);
    configure_hidden(&mut cmd);

    let Ok(output) = cmd.output() else {
        return (None, None);
    };
    if !output.status.success() {
        return (None, None);
    }
    let text = String::from_utf8_lossy(&output.stdout);
    parse_nvidia_smi_csv(&text)
}

fn parse_nvidia_smi_csv(raw: &str) -> (Option<u64>, Option<u64>) {
    for line in raw.lines() {
        let trimmed = line.trim();
        if trimmed.is_empty() {
            continue;
        }
        let mut parts = trimmed.split(',').map(str::trim);
        if let (Some(free_str), Some(total_str)) = (parts.next(), parts.next())
            && let (Ok(free), Ok(total)) = (free_str.parse::<u64>(), total_str.parse::<u64>())
        {
            return (Some(free), Some(total));
        }
    }
    (None, None)
}

#[cfg(windows)]
fn query_system_ram_mb() -> (u64, u64) {
    // Try fast `wmic` first, then PowerShell `Get-CimInstance` if `wmic` is unavailable.
    let mut wmic = Command::new("wmic");
    wmic.args(["OS", "get", "FreePhysicalMemory,TotalVisibleMemorySize", "/value"]);
    configure_hidden(&mut wmic);
    if let Ok(output) = wmic.output()
        && output.status.success()
        && let Some(pair) = parse_wmic_ram_kb(&String::from_utf8_lossy(&output.stdout))
    {
        return (pair.0 / 1024, pair.1 / 1024);
    }

    let mut ps = Command::new("powershell");
    ps.args([
        "-NoProfile",
        "-Command",
        "(Get-CimInstance Win32_OperatingSystem | Select-Object FreePhysicalMemory,TotalVisibleMemorySize | ConvertTo-Json -Compress)",
    ]);
    configure_hidden(&mut ps);
    if let Ok(output) = ps.output()
        && output.status.success()
        && let Some(pair) = parse_ps_ram_kb(&String::from_utf8_lossy(&output.stdout))
    {
        return (pair.0 / 1024, pair.1 / 1024);
    }

    (0, 0)
}

#[cfg(not(windows))]
fn query_system_ram_mb() -> (u64, u64) {
    let Ok(meminfo) = std::fs::read_to_string("/proc/meminfo") else {
        return (0, 0);
    };
    let mut total_kb = 0u64;
    let mut avail_kb = 0u64;
    for line in meminfo.lines() {
        if let Some(rest) = line.strip_prefix("MemTotal:") {
            total_kb = parse_meminfo_kb(rest);
        } else if let Some(rest) = line.strip_prefix("MemAvailable:") {
            avail_kb = parse_meminfo_kb(rest);
        }
    }
    (avail_kb / 1024, total_kb / 1024)
}

#[cfg(not(windows))]
fn parse_meminfo_kb(raw: &str) -> u64 {
    raw.split_whitespace()
        .next()
        .and_then(|s| s.parse::<u64>().ok())
        .unwrap_or(0)
}

fn parse_wmic_ram_kb(raw: &str) -> Option<(u64, u64)> {
    let mut free_kb = None;
    let mut total_kb = None;
    for line in raw.lines() {
        let trimmed = line.trim();
        if let Some(val) = trimmed.strip_prefix("FreePhysicalMemory=") {
            free_kb = val.trim().parse::<u64>().ok();
        } else if let Some(val) = trimmed.strip_prefix("TotalVisibleMemorySize=") {
            total_kb = val.trim().parse::<u64>().ok();
        }
    }
    match (free_kb, total_kb) {
        (Some(free), Some(total)) => Some((free, total)),
        _ => None,
    }
}

fn parse_ps_ram_kb(raw: &str) -> Option<(u64, u64)> {
    let val: serde_json::Value = serde_json::from_str(raw.trim()).ok()?;
    let free = val.get("FreePhysicalMemory")?.as_u64()?;
    let total = val.get("TotalVisibleMemorySize")?.as_u64()?;
    Some((free, total))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_wmic_ps_and_nvidia_smi_outputs() {
        assert_eq!(
            parse_wmic_ram_kb(
                "\r\nFreePhysicalMemory=4194304\r\nTotalVisibleMemorySize=16777216\r\n"
            ),
            Some((4_194_304, 16_777_216))
        );
        assert_eq!(
            parse_ps_ram_kb(r#"{"FreePhysicalMemory":2097152,"TotalVisibleMemorySize":16777216}"#),
            Some((2_097_152, 16_777_216))
        );
        assert_eq!(parse_nvidia_smi_csv("6424, 8188\n"), (Some(6424), Some(8188)));
    }

    #[test]
    fn budget_and_vram_release_verification_work() {
        let probe = Arc::new(MockHardwareProbe::new(HardwareSnapshot {
            free_ram_mb: 3200,
            total_ram_mb: 16384,
            free_vram_mb: Some(6200),
            total_vram_mb: Some(8188),
        }));
        let rm = ResourceManager::new(probe.clone());

        assert!(rm.check_budget(1024, 4500).is_ok());
        assert!(matches!(
            rm.check_budget(4096, 4500),
            Err(ResourceBudgetError::InsufficientRam { .. })
        ));
        assert!(matches!(
            rm.check_budget(1024, 7000),
            Err(ResourceBudgetError::InsufficientVram { .. })
        ));

        probe.set_free_vram_mb(Some(1200));
        assert!(!rm.verify_vram_released(Some(6200), 256));

        probe.set_free_vram_mb(Some(6050));
        assert!(rm.verify_vram_released(Some(6200), 256));
    }
}
