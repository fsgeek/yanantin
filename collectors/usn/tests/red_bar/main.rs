//! The red bar: rules 6 and 7 of docs/handoff-windows-usn-collector.md, enforced on the source.
//!
//! - Rule 6, no mock fallback, ever: the collector holds no record generator and no source of records other
//!   than the real volume.
//! - Rule 7, the collector never changes what it observes: no journal-changing FSCTL, volumes opened for
//!   reading only.
//!
//! These are allowlists, not denylists: anything not named here fails, so a new FSCTL, access right,
//! dependency or `Source` implementation has to be argued for by editing this file, in review, where it can be
//! seen. Each check also proves it can fail (the `*_catches_*` tests), because a red bar that cannot go red
//! is decoration. Plain text scanning, no Windows API, so it runs on Linux too.

use std::fs;
use std::path::{Path, PathBuf};

/// The only FSCTLs the collector may name: one to identify the volume, two to read the journal.
const ALLOWED_FSCTLS: &[&str] = &["FSCTL_GET_NTFS_VOLUME_DATA", "FSCTL_QUERY_USN_JOURNAL", "FSCTL_READ_USN_JOURNAL"];

/// Access rights and flags that mean "write, delete or change security". None may appear in the source.
const FORBIDDEN_ACCESS: &[&str] = &[
    "GENERIC_WRITE",
    "GENERIC_ALL",
    "FILE_GENERIC_WRITE",
    "FILE_WRITE_DATA",
    "FILE_APPEND_DATA",
    "FILE_WRITE_ATTRIBUTES",
    "FILE_WRITE_EA",
    "FILE_ALL_ACCESS",
    "WRITE_DAC",
    "WRITE_OWNER",
    "FILE_FLAG_DELETE_ON_CLOSE",
];

/// Words that name a record generator. Banned anywhere in `src/`, comments included: the real collector has
/// no reason to say them, and the synthetic twin lives elsewhere with its own provider id.
const GENERATOR_WORDS: &[&str] = &["mock", "fake", "dummy", "synthetic", "placeholder", "simulat"];

/// The crate's whole dependency set. A random-number or fixture crate would have to be added here first.
const ALLOWED_DEPENDENCIES: &[&str] = &["base64", "serde_json", "sha2", "windows-sys"];

fn crate_dir() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
}

fn sources() -> Vec<(String, String)> {
    let mut out = Vec::new();
    let mut stack = vec![crate_dir().join("src")];
    while let Some(dir) = stack.pop() {
        for e in fs::read_dir(&dir).unwrap() {
            let p = e.unwrap().path();
            if p.is_dir() {
                stack.push(p);
            } else if p.extension().is_some_and(|x| x == "rs") {
                out.push((rel(&p), fs::read_to_string(&p).unwrap()));
            }
        }
    }
    assert!(out.len() >= 5, "red bar found too few sources ({}); is it scanning the right place?", out.len());
    out
}

fn rel(p: &Path) -> String {
    p.strip_prefix(crate_dir()).unwrap().display().to_string().replace('\\', "/")
}

fn words(text: &str) -> impl Iterator<Item = (usize, &str)> {
    text.lines().enumerate().flat_map(|(i, line)| {
        line.split(|c: char| !(c.is_ascii_alphanumeric() || c == '_')).filter(|w| !w.is_empty()).map(move |w| (i + 1, w))
    })
}

// ---- the checks, as functions over text so each can be shown to fail ----

/// FSCTL names outside the allowlist.
fn unlisted_fsctls(text: &str) -> Vec<String> {
    words(text)
        .filter(|(_, w)| w.starts_with("FSCTL_") && !ALLOWED_FSCTLS.contains(w))
        .map(|(n, w)| format!("line {n}: {w}"))
        .collect()
}

/// Integer literals that look like a file-system control code (device type 9), which would bypass the names.
fn raw_fsctl_codes(text: &str) -> Vec<String> {
    words(text)
        .filter_map(|(n, w)| {
            let hex = w.strip_prefix("0x").or_else(|| w.strip_prefix("0X"))?;
            let digits: String = hex.chars().filter(|c| *c != '_').take_while(|c| c.is_ascii_hexdigit()).collect();
            let v = u64::from_str_radix(&digits, 16).ok()?;
            (v >> 16 == 9 && v < 0x10_0000).then(|| format!("line {n}: {w}"))
        })
        .collect()
}

fn forbidden_access(text: &str) -> Vec<String> {
    words(text).filter(|(_, w)| FORBIDDEN_ACCESS.contains(w)).map(|(n, w)| format!("line {n}: {w}")).collect()
}

/// Every call to `CreateFileW` must ask for `GENERIC_READ` and nothing else.
fn non_read_opens(text: &str) -> Vec<String> {
    let mut bad = Vec::new();
    for (i, _) in text.match_indices("CreateFileW(") {
        let call: String = text[i..].chars().take_while(|c| *c != ';').collect();
        let args: Vec<&str> = call.splitn(3, ',').collect();
        let access = args.get(1).map(|a| a.trim()).unwrap_or("");
        if access != "GENERIC_READ" {
            bad.push(format!("CreateFileW with access `{access}`"));
        }
    }
    bad
}

fn generator_words(text: &str) -> Vec<String> {
    let lower = text.to_lowercase();
    let mut bad = Vec::new();
    for (n, line) in lower.lines().enumerate() {
        for w in GENERATOR_WORDS {
            if line.contains(w) {
                bad.push(format!("line {}: `{w}`", n + 1));
            }
        }
    }
    bad
}

/// `impl ... Source for ...` blocks: the production source must be the only one in `src/`.
fn source_impls(text: &str) -> usize {
    text.lines()
        .filter(|l| {
            let t = l.trim_start();
            t.starts_with("impl") && (t.contains(" Source for ") || t.contains("::Source for "))
        })
        .count()
}

/// Glob imports from windows-sys would bring every FSCTL into scope unnamed.
fn windows_globs(text: &str) -> Vec<String> {
    text.lines()
        .enumerate()
        .filter(|(_, l)| l.contains("windows_sys") && l.contains('*'))
        .map(|(n, l)| format!("line {}: {}", n + 1, l.trim()))
        .collect()
}

fn dependency_names(cargo_toml: &str) -> Vec<String> {
    let mut names = Vec::new();
    let mut in_deps = false;
    for line in cargo_toml.lines() {
        let t = line.trim();
        if t.starts_with('[') {
            in_deps = t.ends_with("dependencies]") && !t.contains("dev-dependencies");
            continue;
        }
        if in_deps && !t.is_empty() && !t.starts_with('#') {
            if let Some((name, _)) = t.split_once('=') {
                names.push(name.trim().trim_matches('"').to_string());
            }
        }
    }
    names
}

fn report(rule: &str, found: Vec<(String, Vec<String>)>) {
    let found: Vec<_> = found.into_iter().filter(|(_, v)| !v.is_empty()).collect();
    assert!(
        found.is_empty(),
        "{rule}\n{}",
        found.iter().map(|(f, v)| format!("  {f}: {}", v.join("; "))).collect::<Vec<_>>().join("\n")
    );
}

// ---- the red bar itself ----

#[test]
fn rule7_only_the_three_reading_fsctls() {
    report(
        "rule 7: the collector may name only FSCTL_GET_NTFS_VOLUME_DATA, FSCTL_QUERY_USN_JOURNAL and \
         FSCTL_READ_USN_JOURNAL (no create, delete, enum, write-close-record or range-tracking FSCTLs)",
        sources().into_iter().map(|(f, t)| (f, unlisted_fsctls(&t))).collect(),
    );
    report(
        "rule 7: no raw file-system control codes (0x0009xxxx); use the allowlisted names",
        sources().into_iter().map(|(f, t)| (f, raw_fsctl_codes(&t))).collect(),
    );
    report(
        "rule 7: no glob imports from windows-sys (they bring every FSCTL into scope)",
        sources().into_iter().map(|(f, t)| (f, windows_globs(&t))).collect(),
    );
}

#[test]
fn rule7_volumes_are_opened_for_reading_only() {
    report(
        "rule 7: no write, delete or security-changing access rights anywhere in src/",
        sources().into_iter().map(|(f, t)| (f, forbidden_access(&t))).collect(),
    );
    report(
        "rule 7: every CreateFileW asks for GENERIC_READ alone",
        sources().into_iter().map(|(f, t)| (f, non_read_opens(&t))).collect(),
    );
    let opens: usize = sources().iter().map(|(_, t)| t.matches("CreateFileW(").count()).sum();
    assert!(opens >= 1, "rule 7: found no CreateFileW call to check; the scan is not seeing the volume code");
}

#[test]
fn rule6_no_record_generator() {
    report(
        "rule 6: words that name a record generator are not allowed in src/ (the synthetic twin lives elsewhere)",
        sources().into_iter().map(|(f, t)| (f, generator_words(&t))).collect(),
    );
    let impls: usize = sources().iter().map(|(_, t)| source_impls(t)).sum();
    assert_eq!(impls, 1, "rule 6: src/ must hold exactly one `Source` implementation, the real volume; found {impls}");
    let toml = fs::read_to_string(crate_dir().join("Cargo.toml")).unwrap();
    let extra: Vec<_> = dependency_names(&toml).into_iter().filter(|d| !ALLOWED_DEPENDENCIES.contains(&d.as_str())).collect();
    assert!(extra.is_empty(), "rule 6: dependencies outside the allowlist: {extra:?}");
    assert!(dependency_names(&toml).len() >= 3, "rule 6: found too few dependencies; the Cargo.toml scan is broken");
}

// ---- proof that each check can fail ----

#[test]
fn checks_catch_journal_changing_fsctls() {
    assert_eq!(unlisted_fsctls("let c = FSCTL_CREATE_USN_JOURNAL;").len(), 1);
    assert_eq!(unlisted_fsctls("use x::{FSCTL_DELETE_USN_JOURNAL, FSCTL_ENUM_USN_DATA};").len(), 2);
    assert!(unlisted_fsctls("FSCTL_READ_USN_JOURNAL FSCTL_QUERY_USN_JOURNAL").is_empty());
    assert_eq!(raw_fsctl_codes("ioctl(0x000900E7)").len(), 1, "FSCTL_CREATE_USN_JOURNAL by number");
    assert_eq!(raw_fsctl_codes("ioctl(0x0009_00f8)").len(), 1, "FSCTL_DELETE_USN_JOURNAL by number");
    assert!(raw_fsctl_codes("let mask = 0xFFFF_FFFF; let v = 0x0001_0000;").is_empty());
    assert_eq!(windows_globs("use windows_sys::Win32::System::Ioctl::*;").len(), 1);
}

#[test]
fn checks_catch_write_access() {
    assert_eq!(forbidden_access("CreateFileW(p, GENERIC_READ | GENERIC_WRITE, 0)").len(), 1);
    assert_eq!(non_read_opens("CreateFileW(p, GENERIC_READ | GENERIC_WRITE, share, null());").len(), 1);
    assert_eq!(non_read_opens("CreateFileW(p, FILE_ALL_ACCESS, share, null());").len(), 1);
    assert!(non_read_opens("CreateFileW(p, GENERIC_READ, share, null());").is_empty());
}

#[test]
fn checks_catch_generators() {
    assert_eq!(generator_words("fn mock_records() {}").len(), 1);
    assert_eq!(generator_words("// fall back to Synthetic data").len(), 1);
    assert_eq!(source_impls("impl Source for Real {}\nimpl collect::Source for Canned {}"), 2);
    assert_eq!(dependency_names("[dependencies]\nrand = \"0.9\"\n[dev-dependencies]\nx = 1\n"), vec!["rand".to_string()]);
}
