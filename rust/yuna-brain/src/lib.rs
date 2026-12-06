#![forbid(unsafe_code)]

pub mod composer;
pub mod consistency;
pub mod emotion_pad;
pub mod mood;
pub mod persona;
pub mod style;
pub mod validator;

use std::{
    fs::File,
    io::{self, Read},
    path::Path,
    sync::Arc,
};

const MAX_SYSTEM_PROMPT_BYTES: u64 = 64 * 1024;

/// Load a trusted precomposed file or the existing system/personality assets.
/// Call at startup so an in-flight turn and its fallback share one snapshot.
pub fn load_system_prompt(path: &Path) -> io::Result<Arc<str>> {
    if !path.is_dir() {
        return read_system_prompt(File::open(path)?);
    }
    let mut sections = Vec::new();
    let mut remaining = MAX_SYSTEM_PROMPT_BYTES;
    for (filename, header) in [
        ("system.md", "===== SYSTEM ====="),
        ("personality.md", "===== PERSONALITY ====="),
    ] {
        let file = match File::open(path.join(filename)) {
            Ok(file) => file,
            Err(error) if error.kind() == io::ErrorKind::NotFound => continue,
            Err(error) => return Err(error),
        };
        let mut text = String::new();
        let count = file.take(remaining + 1).read_to_string(&mut text)?;
        if count as u64 > remaining {
            return Err(invalid_prompt());
        }
        remaining -= count as u64;
        if !text.is_empty() {
            // Path.read_text uses universal newline decoding in Python.
            let text = text.replace("\r\n", "\n").replace('\r', "\n");
            // Python str.strip includes these four ASCII separators.
            let content = text
                .trim_matches(|ch: char| ch.is_whitespace() || ('\u{1c}'..='\u{1f}').contains(&ch));
            sections.push(if content.is_empty() {
                header.to_owned()
            } else {
                format!("{header}\n{content}")
            });
        }
    }
    let prompt = sections.join("\n\n");
    if prompt.len() as u64 > MAX_SYSTEM_PROMPT_BYTES || prompt.is_empty() {
        return Err(invalid_prompt());
    }
    Ok(prompt.into())
}

fn invalid_prompt() -> io::Error {
    io::Error::new(
        io::ErrorKind::InvalidData,
        "invalid system prompt file size",
    )
}

fn read_system_prompt(source: impl Read) -> io::Result<Arc<str>> {
    let mut text = String::new();
    let bytes = source
        .take(MAX_SYSTEM_PROMPT_BYTES + 1)
        .read_to_string(&mut text)?;
    if bytes as u64 > MAX_SYSTEM_PROMPT_BYTES || text.trim().is_empty() {
        return Err(invalid_prompt());
    }
    Ok(text.into())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    #[test]
    fn composed_assets_match_python_section_rules() {
        let directory = tempfile::tempdir().unwrap();
        fs::write(
            directory.path().join("system.md"),
            "\u{1c}Standing rules.\r\n",
        )
        .unwrap();
        fs::write(directory.path().join("personality.md"), "\nTớ là Yuna 👋\n").unwrap();
        let prompt = load_system_prompt(directory.path()).unwrap();
        assert_eq!(
            &*prompt,
            "===== SYSTEM =====\nStanding rules.\n\n===== PERSONALITY =====\nTớ là Yuna 👋"
        );
        fs::write(directory.path().join("system.md"), " \n").unwrap();
        fs::write(directory.path().join("personality.md"), "").unwrap();
        assert_eq!(
            &*load_system_prompt(directory.path()).unwrap(),
            "===== SYSTEM ====="
        );
    }

    #[test]
    fn files_keep_their_bytes_and_directory_failures_are_bounded() {
        let directory = tempfile::tempdir().unwrap();
        let file = directory.path().join("system.md");
        assert!(load_system_prompt(directory.path()).is_err());
        fs::write(&file, " raw text\n").unwrap();
        assert_eq!(&*load_system_prompt(&file).unwrap(), " raw text\n");
        fs::write(&file, [0xff]).unwrap();
        assert!(load_system_prompt(directory.path()).is_err());
        fs::write(&file, vec![b'x'; MAX_SYSTEM_PROMPT_BYTES as usize]).unwrap();
        assert!(load_system_prompt(directory.path()).is_err());
        fs::write(&file, vec![b'x'; MAX_SYSTEM_PROMPT_BYTES as usize + 1]).unwrap();
        assert!(load_system_prompt(&file).is_err());
        fs::write(&file, " \r\n").unwrap();
        assert!(load_system_prompt(&file).is_err());
        fs::remove_file(&file).unwrap();
        fs::write(directory.path().join("personality.md"), "Name: Yuna").unwrap();
        assert_eq!(
            &*load_system_prompt(directory.path()).unwrap(),
            "===== PERSONALITY =====\nName: Yuna"
        );
    }
}
