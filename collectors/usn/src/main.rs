//! `yanantin-usn --volume C: [--root DIR] [--buffer-bytes N]`
//!
//! Reads one volume's USN journal into a new run directory under `DIR/<volume_key>/` (default
//! `C:\yanantin-runs\usn`). Needs administrator rights to open the volume. Exit codes: CONTRACT.md.

use std::path::PathBuf;
use std::process::ExitCode;

fn usage() -> ! {
    eprintln!("usage: yanantin-usn --volume <letter>: [--root <dir>] [--buffer-bytes <n>]");
    std::process::exit(64);
}

struct Args {
    letter: char,
    root: PathBuf,
    buffer_bytes: usize,
}

fn parse_args() -> Args {
    let mut letter = None;
    let mut root = PathBuf::from(r"C:\yanantin-runs\usn");
    let mut buffer_bytes = 1 << 20;
    let mut it = std::env::args().skip(1);
    while let Some(a) = it.next() {
        match a.as_str() {
            "--volume" => {
                let v = it.next().unwrap_or_else(|| usage());
                let c = v.chars().next().filter(|c| c.is_ascii_alphabetic()).unwrap_or_else(|| usage());
                if !(v.len() == 1 || v == format!("{c}:") || v == format!("{c}:\\")) {
                    usage();
                }
                letter = Some(c.to_ascii_uppercase());
            }
            "--root" => root = PathBuf::from(it.next().unwrap_or_else(|| usage())),
            "--buffer-bytes" => {
                buffer_bytes = it.next().and_then(|v| v.parse().ok()).unwrap_or_else(|| usage());
            }
            _ => usage(),
        }
    }
    Args { letter: letter.unwrap_or_else(|| usage()), root, buffer_bytes }
}

#[cfg(windows)]
fn main() -> ExitCode {
    use yanantin_usn::collect::{self, EXIT_OPEN_OR_QUERY, EXIT_WRITE, Identity, Options, Source};
    use yanantin_usn::time::now_filetime;
    use yanantin_usn::win::{self, Volume};

    struct Real(Volume);
    impl Source for Real {
        fn query(&mut self) -> Result<Vec<u8>, u32> {
            self.0.query_journal()
        }
        fn read(&mut self, journal_id: u64, start_usn: i64, out: &mut [u8]) -> Result<usize, u32> {
            self.0.read_journal(journal_id, start_usn, out)
        }
        fn message(&self, code: u32) -> String {
            win::error_message(code)
        }
    }

    let args = parse_args();
    // Without an open volume there is no volume identity, so no run directory: report and exit.
    let vol = match win::open_volume(args.letter) {
        Ok(v) => v,
        Err(code) => {
            eprintln!("yanantin-usn: cannot open {}: ({code}) {}", args.letter, win::error_message(code));
            return ExitCode::from(EXIT_OPEN_OR_QUERY as u8);
        }
    };
    let serial = match vol.ntfs_serial() {
        Ok(s) => s,
        Err(code) => {
            eprintln!("yanantin-usn: cannot read NTFS volume data for {}: ({code}) {}", vol.path, win::error_message(code));
            return ExitCode::from(EXIT_OPEN_OR_QUERY as u8);
        }
    };
    let id = Identity {
        volume_path: vol.path.clone(),
        volume_guid_path: win::volume_guid_path(args.letter),
        volume_serial: serial,
    };
    let opts = Options {
        root: args.root,
        buffer_bytes: args.buffer_bytes,
        collector_version: env!("CARGO_PKG_VERSION").into(),
    };
    let mut src = Real(vol);
    match collect::run(&mut src, &id, &opts, &mut now_filetime) {
        Ok(out) => {
            eprintln!("yanantin-usn: {} (exit {})", out.run_dir.display(), out.exit_code);
            ExitCode::from(out.exit_code as u8)
        }
        Err(e) => {
            eprintln!("yanantin-usn: cannot write the run directory: {e}");
            ExitCode::from(EXIT_WRITE as u8)
        }
    }
}

#[cfg(not(windows))]
fn main() -> ExitCode {
    let _ = parse_args;
    eprintln!("yanantin-usn reads NTFS USN journals and runs only on Windows.");
    ExitCode::from(64)
}
