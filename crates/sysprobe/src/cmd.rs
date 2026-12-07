//! Read-only process execution with timeouts, abstracted for tests.

use std::collections::HashMap;
use std::io::Read;
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

#[derive(Debug, thiserror::Error, Clone, PartialEq)]
pub enum CommandError {
    #[error("`{0}` is not installed or not on PATH")]
    NotFound(String),
    #[error("`{0}` timed out after {1:?}")]
    Timeout(String, Duration),
    #[error("failed to run `{0}`: {1}")]
    Io(String, String),
}

#[derive(Debug, Clone, PartialEq)]
pub struct CommandOutput {
    pub code: Option<i32>,
    pub stdout: String,
    pub stderr: String,
}

impl CommandOutput {
    pub fn success(&self) -> bool {
        self.code == Some(0)
    }

    /// Stdout when the command succeeded, otherwise a short error description.
    pub fn ok_stdout(self) -> Result<String, String> {
        if self.success() {
            Ok(self.stdout)
        } else {
            let detail: String = self.stderr.trim().chars().take(200).collect();
            Err(format!("exit status {:?}: {detail}", self.code))
        }
    }
}

pub trait CommandRunner: Send + Sync {
    fn run(&self, program: &str, args: &[&str], timeout: Duration) -> Result<CommandOutput, CommandError>;
}

/// Executes real processes. Only ever used with read-only query commands.
#[derive(Debug, Default, Clone, Copy)]
pub struct SystemRunner;

impl CommandRunner for SystemRunner {
    fn run(&self, program: &str, args: &[&str], timeout: Duration) -> Result<CommandOutput, CommandError> {
        let mut command = Command::new(program);
        command.args(args).stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::piped());
        // Stable, untranslated tool output.
        command.env("LC_ALL", "C").env("LANG", "C");
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            const CREATE_NO_WINDOW: u32 = 0x0800_0000;
            command.creation_flags(CREATE_NO_WINDOW);
        }
        let mut child = command.spawn().map_err(|e| match e.kind() {
            std::io::ErrorKind::NotFound => CommandError::NotFound(program.to_string()),
            _ => CommandError::Io(program.to_string(), e.to_string()),
        })?;

        let mut stdout = child.stdout.take().expect("stdout piped");
        let mut stderr = child.stderr.take().expect("stderr piped");
        let out_reader = std::thread::spawn(move || {
            let mut buf = Vec::new();
            let _ = stdout.read_to_end(&mut buf);
            buf
        });
        let err_reader = std::thread::spawn(move || {
            let mut buf = Vec::new();
            let _ = stderr.read_to_end(&mut buf);
            buf
        });

        let started = Instant::now();
        let status = loop {
            match child.try_wait() {
                Ok(Some(status)) => break status,
                Ok(None) if started.elapsed() >= timeout => {
                    let _ = child.kill();
                    let _ = child.wait();
                    return Err(CommandError::Timeout(program.to_string(), timeout));
                }
                Ok(None) => std::thread::sleep(Duration::from_millis(15)),
                Err(e) => return Err(CommandError::Io(program.to_string(), e.to_string())),
            }
        };
        Ok(CommandOutput {
            code: status.code(),
            stdout: decode_process_output(&out_reader.join().unwrap_or_default()),
            stderr: decode_process_output(&err_reader.join().unwrap_or_default()),
        })
    }
}

/// Decodes process output. Prefers UTF-8; falls back to UTF-16LE/BE when a BOM is present
/// (Windows PowerShell sometimes emits UTF-16 when stdout is redirected).
fn decode_process_output(bytes: &[u8]) -> String {
    if bytes.starts_with(&[0xFF, 0xFE]) {
        let u16s: Vec<u16> = bytes[2..].chunks_exact(2).map(|c| u16::from_le_bytes([c[0], c[1]])).collect();
        return String::from_utf16_lossy(&u16s);
    }
    if bytes.starts_with(&[0xFE, 0xFF]) {
        let u16s: Vec<u16> = bytes[2..].chunks_exact(2).map(|c| u16::from_be_bytes([c[0], c[1]])).collect();
        return String::from_utf16_lossy(&u16s);
    }
    String::from_utf8_lossy(bytes).into_owned()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn decodes_utf8_and_utf16_bom() {
        assert_eq!(decode_process_output(b"hello"), "hello");
        let mut le = vec![0xFF, 0xFE];
        for u in "hi".encode_utf16() {
            le.extend_from_slice(&u.to_le_bytes());
        }
        assert_eq!(decode_process_output(&le), "hi");
    }
}

/// Deterministic runner for tests: maps `"program arg1 arg2"` to canned results.
/// Unknown commands behave as if the program were not installed.
#[derive(Debug, Default, Clone)]
pub struct MockRunner {
    responses: HashMap<String, Result<CommandOutput, CommandError>>,
}

impl MockRunner {
    pub fn new() -> Self {
        Self::default()
    }

    pub fn with(self, command_line: &str, stdout: &str) -> Self {
        self.with_output(command_line, 0, stdout, "")
    }

    pub fn with_output(mut self, command_line: &str, code: i32, stdout: &str, stderr: &str) -> Self {
        self.responses.insert(
            command_line.to_string(),
            Ok(CommandOutput { code: Some(code), stdout: stdout.to_string(), stderr: stderr.to_string() }),
        );
        self
    }

    pub fn with_error(mut self, command_line: &str, error: CommandError) -> Self {
        self.responses.insert(command_line.to_string(), Err(error));
        self
    }
}

impl CommandRunner for MockRunner {
    fn run(&self, program: &str, args: &[&str], _timeout: Duration) -> Result<CommandOutput, CommandError> {
        let key = std::iter::once(program).chain(args.iter().copied()).collect::<Vec<_>>().join(" ");
        self.responses
            .get(&key)
            .cloned()
            .unwrap_or_else(|| Err(CommandError::NotFound(program.to_string())))
    }
}
