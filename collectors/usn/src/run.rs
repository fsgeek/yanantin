//! Run directories: writing `records.jsonl` and `manifest.json`, and finding the run to resume from.
//!
//! Contract (CONTRACT.md, "Layout", "Manifest"): a run directory is written once. Every line gets `schema`,
//! `kind`, `run_id`, `volume_key` and `seq`. The manifest is written last (to a temporary name, then renamed),
//! so a run without one is visibly incomplete. Only a complete run (manifest present, parses, counts and
//! sha256 match, `outcome` = `complete`) is used to resume.

use std::collections::BTreeMap;
use std::fs::{self, File};
use std::io::{self, BufWriter, Read, Write};
use std::path::{Path, PathBuf};

use serde_json::{Map, Value, json};
use sha2::{Digest, Sha256};

use crate::continuity::Resume;

pub const RECORD_SCHEMA: &str = "yanantin.usn/1";
pub const MANIFEST_SCHEMA: &str = "yanantin.usn.manifest/1";
pub const RECORDS_FILE: &str = "records.jsonl";
pub const MANIFEST_FILE: &str = "manifest.json";

pub struct RunWriter {
    dir: PathBuf,
    out: BufWriter<File>,
    hasher: Sha256,
    run_id: String,
    volume_key: String,
    lines: u64,
    bytes: u64,
    counts: BTreeMap<String, u64>,
    by_major: BTreeMap<String, u64>,
}

impl RunWriter {
    /// Create `<volume_dir>/<run_id>/` (it must not exist) and open its `records.jsonl`.
    pub fn create(volume_dir: &Path, run_id: &str, volume_key: &str) -> io::Result<RunWriter> {
        fs::create_dir_all(volume_dir)?;
        let dir = volume_dir.join(run_id);
        fs::create_dir(&dir)?; // fails if a run with this id exists: runs are written once
        let file = File::options().write(true).create_new(true).open(dir.join(RECORDS_FILE))?;
        Ok(RunWriter {
            dir,
            out: BufWriter::new(file),
            hasher: Sha256::new(),
            run_id: run_id.into(),
            volume_key: volume_key.into(),
            lines: 0,
            bytes: 0,
            counts: BTreeMap::new(),
            by_major: BTreeMap::new(),
        })
    }

    pub fn dir(&self) -> &Path {
        &self.dir
    }

    /// Append one record of `kind`, adding the run-level fields.
    pub fn write(&mut self, kind: &str, mut fields: Map<String, Value>) -> io::Result<()> {
        fields.insert("schema".into(), json!(RECORD_SCHEMA));
        fields.insert("kind".into(), json!(kind));
        fields.insert("run_id".into(), json!(self.run_id));
        fields.insert("volume_key".into(), json!(self.volume_key));
        fields.insert("seq".into(), json!(self.lines));
        if kind == "usn_record" {
            if let Some(major) = fields.get("major_version") {
                *self.by_major.entry(major.to_string()).or_default() += 1;
            }
        }
        let mut line = serde_json::to_vec(&Value::Object(fields)).map_err(io::Error::other)?;
        line.push(b'\n');
        self.out.write_all(&line)?;
        self.hasher.update(&line);
        self.lines += 1;
        self.bytes += line.len() as u64;
        *self.counts.entry(kind.into()).or_default() += 1;
        Ok(())
    }

    /// Close `records.jsonl`, then write `manifest.json`. `fields` supplies the run facts the writer doesn't
    /// track (`started_utc`, `finished_utc`, `outcome`, `journal_id`, `start_usn`, `next_usn`, ...).
    pub fn finish(mut self, mut fields: Map<String, Value>) -> io::Result<PathBuf> {
        self.out.flush()?;
        self.out.get_ref().sync_all()?;
        let sha = hex(&self.hasher.finalize());
        let mut counts: Map<String, Value> = self.counts.iter().map(|(k, v)| (k.clone(), json!(v))).collect();
        counts.insert(
            "usn_record_by_major_version".into(),
            Value::Object(self.by_major.iter().map(|(k, v)| (k.clone(), json!(v))).collect()),
        );
        fields.insert("schema".into(), json!(MANIFEST_SCHEMA));
        fields.insert("run_id".into(), json!(self.run_id));
        fields.insert("volume_key".into(), json!(self.volume_key));
        fields.insert("counts".into(), Value::Object(counts));
        fields.insert(
            "records".into(),
            json!({"path": RECORDS_FILE, "lines": self.lines, "bytes": self.bytes, "sha256": sha}),
        );
        let body = serde_json::to_vec_pretty(&Value::Object(fields)).map_err(io::Error::other)?;
        let tmp = self.dir.join("manifest.json.partial");
        {
            let mut f = File::options().write(true).create_new(true).open(&tmp)?;
            f.write_all(&body)?;
            f.write_all(b"\n")?;
            f.sync_all()?;
        }
        let path = self.dir.join(MANIFEST_FILE);
        fs::rename(&tmp, &path)?;
        Ok(path)
    }
}

/// A run directory that was passed over when looking for the run to resume from, and why.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Skipped {
    pub run_id: String,
    pub why: String,
}

/// Find the latest complete run under `volume_dir`. Runs are tried newest first (run ids sort by time);
/// each newer run that is not complete is reported in the second value.
pub fn find_resume(volume_dir: &Path) -> io::Result<(Option<Resume>, Vec<Skipped>)> {
    let mut skipped = Vec::new();
    let mut runs: Vec<String> = match fs::read_dir(volume_dir) {
        Ok(rd) => rd
            .filter_map(|e| e.ok())
            .filter(|e| e.file_type().map(|t| t.is_dir()).unwrap_or(false))
            .filter_map(|e| e.file_name().into_string().ok())
            .collect(),
        Err(e) if e.kind() == io::ErrorKind::NotFound => return Ok((None, skipped)),
        Err(e) => return Err(e),
    };
    runs.sort();
    for run_id in runs.into_iter().rev() {
        match check_run(&volume_dir.join(&run_id)) {
            Ok(resume) => return Ok((Some(resume), skipped)),
            Err(why) => skipped.push(Skipped { run_id, why }),
        }
    }
    Ok((None, skipped))
}

/// Verify one run directory and return what it leaves for the next run, or why it can't be used.
pub fn check_run(dir: &Path) -> Result<Resume, String> {
    let text = fs::read_to_string(dir.join(MANIFEST_FILE)).map_err(|e| format!("no readable manifest: {e}"))?;
    let m: Value = serde_json::from_str(&text).map_err(|e| format!("manifest does not parse: {e}"))?;
    let s = |k: &str| m.get(k).and_then(Value::as_str).map(str::to_string);
    if s("schema").as_deref() != Some(MANIFEST_SCHEMA) {
        return Err(format!("manifest schema is {:?}, not {MANIFEST_SCHEMA}", s("schema")));
    }
    let rec = m.get("records").ok_or("manifest has no records entry")?;
    let want_lines = rec.get("lines").and_then(Value::as_u64).ok_or("manifest records.lines missing")?;
    let want_bytes = rec.get("bytes").and_then(Value::as_u64).ok_or("manifest records.bytes missing")?;
    let want_sha = rec.get("sha256").and_then(Value::as_str).ok_or("manifest records.sha256 missing")?;
    let (lines, bytes, sha) = digest_file(&dir.join(RECORDS_FILE)).map_err(|e| format!("records unreadable: {e}"))?;
    if (lines, bytes) != (want_lines, want_bytes) || sha != want_sha {
        return Err(format!(
            "records.jsonl does not match its manifest (lines {lines}/{want_lines}, bytes {bytes}/{want_bytes}, sha256 {})",
            if sha == want_sha { "matches" } else { "differs" }
        ));
    }
    if s("outcome").as_deref() != Some("complete") {
        return Err(format!("outcome is {:?}", s("outcome")));
    }
    let parse_u = |k: &str| s(k).and_then(|v| v.parse::<u64>().ok()).ok_or(format!("manifest {k} missing"));
    let parse_i = |k: &str| s(k).and_then(|v| v.parse::<i64>().ok()).ok_or(format!("manifest {k} missing"));
    Ok(Resume {
        run_id: s("run_id").ok_or("manifest run_id missing")?,
        journal_id: parse_u("journal_id")?,
        next_usn: parse_i("next_usn")?,
        last_record_timestamp_utc: s("last_record_timestamp_utc"),
        finished_utc: s("finished_utc").ok_or("manifest finished_utc missing")?,
    })
}

fn digest_file(path: &Path) -> io::Result<(u64, u64, String)> {
    let mut f = File::open(path)?;
    let mut hasher = Sha256::new();
    let (mut lines, mut bytes) = (0u64, 0u64);
    let mut buf = vec![0u8; 1 << 16];
    loop {
        let n = f.read(&mut buf)?;
        if n == 0 {
            break;
        }
        hasher.update(&buf[..n]);
        bytes += n as u64;
        lines += buf[..n].iter().filter(|&&b| b == b'\n').count() as u64;
    }
    Ok((lines, bytes, hex(&hasher.finalize())))
}

fn hex(bytes: &[u8]) -> String {
    bytes.iter().map(|b| format!("{b:02x}")).collect()
}
