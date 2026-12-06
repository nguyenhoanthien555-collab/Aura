use std::fmt;
use std::path::Path;

use serde::{Deserialize, Serialize};
use sqlx::{Row, SqliteConnection, SqlitePool};

pub const CORE_SELF_BELIEFS: &str = "core_self_beliefs";
pub const CORE_USER_HOAN_THIEN: &str = "core_user_hoan_thien";
pub const CORE_ACTIVE_PROJECTS: &str = "core_active_projects";
pub const CORE_RUNNING_JOKES: &str = "core_running_jokes";

const DEFAULT_BLOCKS: &[(&str, &str, usize)] = &[
    (
        CORE_SELF_BELIEFS,
        "Yuna's persistent self-beliefs, voice boundaries, and core values.",
        2000,
    ),
    (
        CORE_USER_HOAN_THIEN,
        "Persistent core facts, preferences, and relationship context about Hoan Thien.",
        2000,
    ),
    (
        CORE_ACTIVE_PROJECTS,
        "Active engineering and creative projects currently in progress.",
        2000,
    ),
    (
        CORE_RUNNING_JOKES,
        "Shared inside jokes, banter motifs, and recurring light-hearted callbacks.",
        1500,
    ),
];

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub enum SecretKind {
    ApiKey,
    PrivateKey,
    CredentialOrOtp,
    CreditCard,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct SecretViolation {
    pub kind: SecretKind,
    pub detail: String,
}

impl fmt::Display for SecretViolation {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{:?}: {}", self.kind, self.detail)
    }
}

impl std::error::Error for SecretViolation {}

/// Strict zero-dependency credential, API key, OTP, password, and Luhn payment
/// card detector for safeguarding persistent Core Memory and Diary writes.
pub struct SecretSanitizer;

impl SecretSanitizer {
    pub fn contains_secret(text: &str) -> bool {
        Self::inspect(text).is_err()
    }

    pub fn inspect(text: &str) -> Result<(), SecretViolation> {
        if text.trim().is_empty() {
            return Ok(());
        }

        if let Some(detail) = detect_api_key_or_private_key(text) {
            let kind = if detail.contains("private key") {
                SecretKind::PrivateKey
            } else {
                SecretKind::ApiKey
            };
            return Err(SecretViolation { kind, detail });
        }

        if let Some(detail) = detect_credential_or_otp(text) {
            return Err(SecretViolation {
                kind: SecretKind::CredentialOrOtp,
                detail,
            });
        }

        if let Some(detail) = detect_luhn_card(text) {
            return Err(SecretViolation {
                kind: SecretKind::CreditCard,
                detail,
            });
        }

        Ok(())
    }

    /// Replace detected secret spans with explicit redaction markers.
    pub fn redact(text: &str) -> String {
        if text.is_empty() {
            return String::new();
        }
        let mut out = text.to_string();
        for (start, end, replacement) in find_redaction_spans(text) {
            if start < end && end <= out.len() {
                out.replace_range(start..end, replacement);
            }
        }
        out
    }
}

fn is_token_char(b: u8) -> bool {
    b.is_ascii_alphanumeric() || b == b'-' || b == b'_'
}

fn is_boundary_before(bytes: &[u8], idx: usize) -> bool {
    idx == 0 || !bytes[idx - 1].is_ascii_alphanumeric()
}

fn token_len_at(bytes: &[u8], start: usize) -> usize {
    let mut i = start;
    while i < bytes.len() && is_token_char(bytes[i]) {
        i += 1;
    }
    i - start
}

fn detect_api_key_or_private_key(text: &str) -> Option<String> {
    let bytes = text.as_bytes();
    let lower = text.to_ascii_lowercase();

    if lower.contains("-----begin ") && lower.contains("private key-----") {
        return Some("PEM private key block detected".into());
    }

    // Google API keys (`AIzaSy...` or standard 39-char `AIza...`)
    let mut pos = 0;
    while let Some(rel) = text[pos..].find("AIza") {
        let idx = pos + rel;
        if is_boundary_before(bytes, idx) {
            let len = token_len_at(bytes, idx);
            if text[idx..].starts_with("AIzaSy") && len >= 12 {
                return Some("Google AIzaSy API key detected".into());
            }
            if len >= 39 {
                return Some("Google AIza API key detected".into());
            }
        }
        pos = idx + 4;
    }

    // OpenAI / Anthropic `sk-` keys, `ant-` keys, GitHub `ghp_`/`github_pat_`
    let prefixes: &[(&str, usize, &str)] = &[
        ("sk-", 11, "sk- API key detected"),
        ("ant-", 24, "ant- API key detected"),
        ("ghp_", 24, "GitHub personal access token detected"),
        ("gho_", 24, "GitHub OAuth token detected"),
        ("ghu_", 24, "GitHub user token detected"),
        ("ghs_", 24, "GitHub server token detected"),
        ("ghr_", 24, "GitHub refresh token detected"),
        ("github_pat_", 30, "GitHub fine-grained PAT detected"),
    ];

    for &(prefix, min_total_len, msg) in prefixes {
        let mut search_from = 0;
        while let Some(rel) = text[search_from..].find(prefix) {
            let idx = search_from + rel;
            if is_boundary_before(bytes, idx) && token_len_at(bytes, idx) >= min_total_len {
                return Some(msg.into());
            }
            search_from = idx + prefix.len();
        }
    }

    // Bearer token headers (`Bearer <token>`)
    let lower_bytes = lower.as_bytes();
    let mut bpos = 0;
    while let Some(rel) = lower[bpos..].find("bearer ") {
        let idx = bpos + rel;
        if is_boundary_before(lower_bytes, idx) {
            let after = text[idx + 7..].trim_start();
            let tok_len = after
                .bytes()
                .take_while(|&b| !b.is_ascii_whitespace() && b != b',' && b != b';')
                .count();
            if tok_len >= 16 {
                return Some("Bearer token detected".into());
            }
        }
        bpos = idx + 7;
    }

    None
}

fn detect_credential_or_otp(text: &str) -> Option<String> {
    let lower = text.to_lowercase();
    let keywords: &[(&str, bool)] = &[
        ("password", false),
        ("passwd", false),
        ("mật khẩu", false),
        ("mat khau", false),
        ("passcode", false),
        ("secret", true),
        ("mã pin", false),
        ("ma pin", false),
        ("api_key", false),
        ("apikey", false),
        ("access_token", false),
        ("private_key", false),
        ("mã otp", false),
        ("ma otp", false),
        ("otp", false),
        ("cvv", false),
        ("cvc", false),
        ("pin", true),
    ];

    for &(kw, require_delimiter_or_digits) in keywords {
        let mut from = 0;
        while let Some(rel) = lower[from..].find(kw) {
            let idx = from + rel;
            let before_ok = idx == 0
                || !lower[..idx]
                    .chars()
                    .next_back()
                    .is_some_and(char::is_alphanumeric);
            let end_kw = idx + kw.len();
            let after_ok = end_kw == lower.len()
                || !lower[end_kw..]
                    .chars()
                    .next()
                    .is_some_and(char::is_alphanumeric);

            if before_ok
                && after_ok
                && has_credential_value(&lower[end_kw..], kw, require_delimiter_or_digits)
            {
                return Some(format!("Sensitive credential pattern near '{kw}'"));
            }
            from = end_kw;
        }
    }

    None
}

fn has_credential_value(rest: &str, kw: &str, require_delimiter_or_digits: bool) -> bool {
    let mut s = rest.trim_start();
    let mut had_explicit_link = false;

    for connector in ["là", "is"] {
        if let Some(stripped) = s.strip_prefix(connector) {
            let boundary = stripped
                .chars()
                .next()
                .is_none_or(|c| c.is_whitespace() || c == ':' || c == '=');
            if boundary {
                s = stripped.trim_start();
                had_explicit_link = true;
                break;
            }
        }
    }

    if let Some(stripped) = s.strip_prefix(':').or_else(|| s.strip_prefix('=')) {
        s = stripped.trim_start();
        had_explicit_link = true;
    }

    let val: String = s
        .chars()
        .take_while(|c| !c.is_whitespace() && *c != ',' && *c != ';' && *c != '.' && *c != ')')
        .collect();
    let val = val.trim_matches(|c| c == '"' || c == '\'' || c == '`');
    if val.chars().count() < 3 {
        return false;
    }

    if require_delimiter_or_digits {
        return had_explicit_link || val.chars().all(|c| c.is_ascii_digit());
    }

    if matches!(kw, "otp" | "mã otp" | "ma otp" | "cvv" | "cvc" | "mã pin" | "ma pin") {
        return had_explicit_link || val.chars().any(|c| c.is_ascii_digit());
    }

    if !had_explicit_link
        && matches!(
            val,
            "reset" | "policy" | "manager" | "field" | "prompt" | "hash" | "hashing" | "flow"
        )
    {
        return false;
    }

    true
}

fn detect_luhn_card(text: &str) -> Option<String> {
    find_luhn_spans(text)
        .into_iter()
        .next()
        .map(|_| "Luhn-valid payment card number detected".to_string())
}

fn find_luhn_spans(text: &str) -> Vec<(usize, usize)> {
    let bytes = text.as_bytes();
    let mut spans = Vec::new();
    let mut i = 0;

    while i < bytes.len() {
        if !bytes[i].is_ascii_digit() {
            i += 1;
            continue;
        }
        // Must start on a non-alphanumeric boundary
        if i > 0 && bytes[i - 1].is_ascii_alphanumeric() {
            while i < bytes.len() && bytes[i].is_ascii_alphanumeric() {
                i += 1;
            }
            continue;
        }

        let start = i;
        let mut end = i;
        let mut digits = Vec::with_capacity(20);
        let mut j = i;
        while j < bytes.len() {
            if bytes[j].is_ascii_digit() {
                digits.push(bytes[j] - b'0');
                j += 1;
                end = j;
            } else if (bytes[j] == b' ' || bytes[j] == b'-')
                && j + 1 < bytes.len()
                && bytes[j + 1].is_ascii_digit()
            {
                j += 1;
            } else {
                break;
            }
        }

        let trailing_alnum = end < bytes.len() && bytes[end].is_ascii_alphabetic();
        if !trailing_alnum && (13..=19).contains(&digits.len()) && luhn_check(&digits) {
            spans.push((start, end));
        }

        i = end.max(i + 1);
    }

    spans
}

fn luhn_check(digits: &[u8]) -> bool {
    if digits.len() < 13 || digits.len() > 19 || digits.iter().all(|&d| d == 0) {
        return false;
    }
    let mut sum = 0u32;
    for (idx, &d) in digits.iter().rev().enumerate() {
        let mut val = u32::from(d);
        if idx % 2 == 1 {
            val *= 2;
            if val > 9 {
                val -= 9;
            }
        }
        sum += val;
    }
    sum.is_multiple_of(10)
}

fn find_redaction_spans(text: &str) -> Vec<(usize, usize, &'static str)> {
    let mut spans: Vec<(usize, usize, &'static str)> = Vec::new();
    let bytes = text.as_bytes();

    for (start, end) in find_luhn_spans(text) {
        spans.push((start, end, "[REDACTED_CARD]"));
    }

    for prefix in ["AIzaSy", "AIza", "sk-", "ant-", "ghp_", "gho_", "ghu_", "ghs_", "ghr_", "github_pat_"] {
        let min_len = match prefix {
            "AIzaSy" => 12,
            "AIza" => 39,
            "sk-" => 11,
            _ => 24,
        };
        let mut pos = 0;
        while let Some(rel) = text[pos..].find(prefix) {
            let idx = pos + rel;
            if is_boundary_before(bytes, idx) {
                let len = token_len_at(bytes, idx);
                if len >= min_len {
                    spans.push((idx, idx + len, "[REDACTED_CREDENTIAL]"));
                }
            }
            pos = idx + prefix.len();
        }
    }

    // Sort descending so replace_range preserves earlier byte offsets
    spans.sort_by(|a, b| b.0.cmp(&a.0).then_with(|| b.1.cmp(&a.1)));
    // Deduplicate overlapping spans
    let mut deduped: Vec<(usize, usize, &'static str)> = Vec::with_capacity(spans.len());
    for span in spans {
        if let Some(last) = deduped.last()
            && span.1 > last.0
        {
            continue;
        }
        deduped.push(span);
    }
    deduped
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct CoreBlock {
    pub label: String,
    pub description: String,
    pub content: String,
    pub char_limit: usize,
    pub char_count: usize,
    pub updated_at: String,
}

#[derive(Debug)]
pub enum CoreMemoryError {
    Sqlx(sqlx::Error),
    UnknownBlock(String),
    InvalidInput(String),
    SecretRejected(SecretViolation),
    BudgetExceeded {
        label: String,
        char_count: usize,
        char_limit: usize,
    },
    TargetNotFound {
        label: String,
        old_text: String,
    },
}

impl fmt::Display for CoreMemoryError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Sqlx(err) => write!(f, "sqlite error: {err}"),
            Self::UnknownBlock(label) => write!(f, "unknown core memory block: '{label}'"),
            Self::InvalidInput(msg) => write!(f, "invalid core memory input: {msg}"),
            Self::SecretRejected(v) => write!(f, "secret rejected by SecretSanitizer: {v}"),
            Self::BudgetExceeded {
                label,
                char_count,
                char_limit,
            } => write!(
                f,
                "core memory block '{label}' budget exceeded ({char_count}/{char_limit} chars)"
            ),
            Self::TargetNotFound { label, old_text } => {
                write!(f, "target text not found in block '{label}': '{old_text}'")
            }
        }
    }
}

impl std::error::Error for CoreMemoryError {}

impl From<sqlx::Error> for CoreMemoryError {
    fn from(err: sqlx::Error) -> Self {
        Self::Sqlx(err)
    }
}

/// Idempotent schema initialization for Letta-style Core Memory Blocks.
/// Never alters `PRAGMA user_version`.
pub async fn migrate_core_blocks(conn: &mut SqliteConnection) -> Result<(), sqlx::Error> {
    sqlx::query(
        "CREATE TABLE IF NOT EXISTS core_memory_blocks (
            label TEXT PRIMARY KEY,
            description TEXT NOT NULL DEFAULT '',
            content TEXT NOT NULL DEFAULT '',
            char_limit INTEGER NOT NULL DEFAULT 2000,
            updated_at TEXT NOT NULL DEFAULT ''
        )",
    )
    .execute(&mut *conn)
    .await?;

    for &(label, description, char_limit) in DEFAULT_BLOCKS {
        sqlx::query(
            "INSERT OR IGNORE INTO core_memory_blocks (label, description, content, char_limit, updated_at)
             VALUES (?, ?, '', ?, '')",
        )
        .bind(label)
        .bind(description)
        .bind(char_limit as i64)
        .execute(&mut *conn)
        .await?;
    }

    Ok(())
}

/// Letta-style SQLite-backed Core Memory Blocks with strict SecretSanitizer
/// enforcement and Unicode character budgets.
#[derive(Clone)]
pub struct CoreMemoryStore {
    db: SqlitePool,
}

impl CoreMemoryStore {
    pub async fn open(path: &Path) -> Result<Self, CoreMemoryError> {
        let db = crate::open_rw_pool(path, true, 4).await?;
        Self::from_pool(db).await
    }

    pub async fn from_pool(db: SqlitePool) -> Result<Self, CoreMemoryError> {
        let mut conn = db.acquire().await?;
        migrate_core_blocks(&mut conn).await?;
        drop(conn);
        Ok(Self { db })
    }

    pub fn pool(&self) -> &SqlitePool {
        &self.db
    }

    pub async fn close(&self) {
        self.db.close().await;
    }

    /// Register or ensure a custom core block exists without overwriting content.
    pub async fn ensure_block(
        &self,
        label: &str,
        description: &str,
        char_limit: usize,
    ) -> Result<CoreBlock, CoreMemoryError> {
        let clean_label = normalize_label(label)?;
        if char_limit == 0 {
            return Err(CoreMemoryError::InvalidInput(
                "char_limit must be > 0".into(),
            ));
        }
        sqlx::query(
            "INSERT OR IGNORE INTO core_memory_blocks (label, description, content, char_limit, updated_at)
             VALUES (?, ?, '', ?, '')",
        )
        .bind(&clean_label)
        .bind(description.trim())
        .bind(char_limit as i64)
        .execute(&self.db)
        .await?;
        self.require_block(&clean_label).await
    }

    pub async fn get_block(&self, label: &str) -> Result<Option<CoreBlock>, CoreMemoryError> {
        let clean_label = normalize_label(label)?;
        let row = sqlx::query(
            "SELECT label, description, content, char_limit, updated_at
             FROM core_memory_blocks WHERE label = ?",
        )
        .bind(&clean_label)
        .fetch_optional(&self.db)
        .await?;
        row.map(block_from_row).transpose()
    }

    pub async fn list_blocks(&self) -> Result<Vec<CoreBlock>, CoreMemoryError> {
        let rows = sqlx::query(
            "SELECT label, description, content, char_limit, updated_at
             FROM core_memory_blocks ORDER BY label ASC",
        )
        .fetch_all(&self.db)
        .await?;
        rows.into_iter().map(block_from_row).collect()
    }

    /// Append text onto an existing block (newline-separated if block already
    /// has content), enforcing SecretSanitizer and char budget before writing.
    pub async fn append(
        &self,
        label: &str,
        addition: &str,
        updated_at: &str,
    ) -> Result<CoreBlock, CoreMemoryError> {
        let clean_label = normalize_label(label)?;
        let trimmed = addition.trim();
        if trimmed.is_empty() {
            return Err(CoreMemoryError::InvalidInput(
                "append text cannot be empty".into(),
            ));
        }
        SecretSanitizer::inspect(trimmed).map_err(CoreMemoryError::SecretRejected)?;

        let mut tx = self.db.begin().await?;
        let current = fetch_block_tx(&mut tx, &clean_label).await?;
        let next_content = if current.content.trim().is_empty() {
            trimmed.to_string()
        } else {
            format!("{}\n{}", current.content.trim_end(), trimmed)
        };
        let char_count = next_content.chars().count();
        if char_count > current.char_limit {
            return Err(CoreMemoryError::BudgetExceeded {
                label: clean_label,
                char_count,
                char_limit: current.char_limit,
            });
        }

        sqlx::query(
            "UPDATE core_memory_blocks SET content = ?, updated_at = ? WHERE label = ?",
        )
        .bind(&next_content)
        .bind(updated_at.trim())
        .bind(&clean_label)
        .execute(&mut *tx)
        .await?;
        let updated = fetch_block_tx(&mut tx, &clean_label).await?;
        tx.commit().await?;
        Ok(updated)
    }

    /// Replace `old_text` with `new_text` inside a core memory block (or delete
    /// `old_text` when `new_text` is empty), enforcing SecretSanitizer & char budget.
    pub async fn replace(
        &self,
        label: &str,
        old_text: &str,
        new_text: &str,
        updated_at: &str,
    ) -> Result<CoreBlock, CoreMemoryError> {
        let clean_label = normalize_label(label)?;
        if old_text.is_empty() {
            return Err(CoreMemoryError::InvalidInput(
                "old_text cannot be empty".into(),
            ));
        }
        SecretSanitizer::inspect(new_text).map_err(CoreMemoryError::SecretRejected)?;

        let mut tx = self.db.begin().await?;
        let current = fetch_block_tx(&mut tx, &clean_label).await?;
        if !current.content.contains(old_text) {
            return Err(CoreMemoryError::TargetNotFound {
                label: clean_label,
                old_text: old_text.to_string(),
            });
        }

        let replaced = current.content.replacen(old_text, new_text.trim(), 1);
        let next_content = clean_block_lines(&replaced);
        let char_count = next_content.chars().count();
        if char_count > current.char_limit {
            return Err(CoreMemoryError::BudgetExceeded {
                label: clean_label,
                char_count,
                char_limit: current.char_limit,
            });
        }

        sqlx::query(
            "UPDATE core_memory_blocks SET content = ?, updated_at = ? WHERE label = ?",
        )
        .bind(&next_content)
        .bind(updated_at.trim())
        .bind(&clean_label)
        .execute(&mut *tx)
        .await?;
        let updated = fetch_block_tx(&mut tx, &clean_label).await?;
        tx.commit().await?;
        Ok(updated)
    }

    /// Overwrite full block content directly after SecretSanitizer and budget checks.
    pub async fn set_content(
        &self,
        label: &str,
        content: &str,
        updated_at: &str,
    ) -> Result<CoreBlock, CoreMemoryError> {
        let clean_label = normalize_label(label)?;
        let normalized = content.trim();
        SecretSanitizer::inspect(normalized).map_err(CoreMemoryError::SecretRejected)?;

        let mut tx = self.db.begin().await?;
        let current = fetch_block_tx(&mut tx, &clean_label).await?;
        let char_count = normalized.chars().count();
        if char_count > current.char_limit {
            return Err(CoreMemoryError::BudgetExceeded {
                label: clean_label,
                char_count,
                char_limit: current.char_limit,
            });
        }

        sqlx::query(
            "UPDATE core_memory_blocks SET content = ?, updated_at = ? WHERE label = ?",
        )
        .bind(normalized)
        .bind(updated_at.trim())
        .bind(&clean_label)
        .execute(&mut *tx)
        .await?;
        let updated = fetch_block_tx(&mut tx, &clean_label).await?;
        tx.commit().await?;
        Ok(updated)
    }

    pub async fn set_budget(
        &self,
        label: &str,
        char_limit: usize,
    ) -> Result<CoreBlock, CoreMemoryError> {
        let clean_label = normalize_label(label)?;
        if char_limit == 0 {
            return Err(CoreMemoryError::InvalidInput(
                "char_limit must be > 0".into(),
            ));
        }
        let mut tx = self.db.begin().await?;
        let current = fetch_block_tx(&mut tx, &clean_label).await?;
        if current.char_count > char_limit {
            return Err(CoreMemoryError::BudgetExceeded {
                label: clean_label,
                char_count: current.char_count,
                char_limit,
            });
        }
        sqlx::query("UPDATE core_memory_blocks SET char_limit = ? WHERE label = ?")
            .bind(char_limit as i64)
            .bind(&clean_label)
            .execute(&mut *tx)
            .await?;
        let updated = fetch_block_tx(&mut tx, &clean_label).await?;
        tx.commit().await?;
        Ok(updated)
    }

    /// Format all core memory blocks into a prompt-ready section with char usage.
    pub async fn render_for_prompt(&self) -> Result<String, CoreMemoryError> {
        let blocks = self.list_blocks().await?;
        let mut out = String::new();
        for block in blocks {
            out.push_str(&format!(
                "<{} chars=\"{}/{}\">\n",
                block.label, block.char_count, block.char_limit
            ));
            if !block.content.is_empty() {
                out.push_str(&block.content);
                out.push('\n');
            }
            out.push_str(&format!("</{}>\n", block.label));
        }
        Ok(out)
    }

    async fn require_block(&self, clean_label: &str) -> Result<CoreBlock, CoreMemoryError> {
        self.get_block(clean_label)
            .await?
            .ok_or_else(|| CoreMemoryError::UnknownBlock(clean_label.to_string()))
    }
}

fn normalize_label(label: &str) -> Result<String, CoreMemoryError> {
    let trimmed = label.trim().to_ascii_lowercase();
    if trimmed.is_empty()
        || trimmed.len() > 64
        || !trimmed
            .bytes()
            .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'_')
    {
        return Err(CoreMemoryError::InvalidInput(format!(
            "invalid block label '{label}'"
        )));
    }
    Ok(trimmed)
}

fn clean_block_lines(raw: &str) -> String {
    raw.lines()
        .map(str::trim_end)
        .filter(|line| !line.is_empty())
        .collect::<Vec<_>>()
        .join("\n")
}

async fn fetch_block_tx(
    tx: &mut sqlx::Transaction<'_, sqlx::Sqlite>,
    clean_label: &str,
) -> Result<CoreBlock, CoreMemoryError> {
    let row = sqlx::query(
        "SELECT label, description, content, char_limit, updated_at
         FROM core_memory_blocks WHERE label = ?",
    )
    .bind(clean_label)
    .fetch_optional(&mut **tx)
    .await?
    .ok_or_else(|| CoreMemoryError::UnknownBlock(clean_label.to_string()))?;
    block_from_row(row)
}

fn block_from_row(row: sqlx::sqlite::SqliteRow) -> Result<CoreBlock, CoreMemoryError> {
    let content: String = row.try_get("content")?;
    let char_limit_raw: i64 = row.try_get("char_limit")?;
    Ok(CoreBlock {
        label: row.try_get("label")?,
        description: row.try_get("description")?,
        char_count: content.chars().count(),
        content,
        char_limit: char_limit_raw.max(1) as usize,
        updated_at: row.try_get("updated_at")?,
    })
}
