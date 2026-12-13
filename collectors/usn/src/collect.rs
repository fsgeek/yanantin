//! One collector run, written against a `Source` so the whole run can be tested off Windows.
//!
//! `Source` is the seam between this pure logic and `win::Volume`. In production it is the real volume and
//! nothing else; there is no fallback source. Tests supply journal *bytes* and Win32 error codes through it,
//! which exercises the same code the real run uses.
//!
//! Contract: CONTRACT.md, all of it. In particular:
//! - A run reads from its planned start up to the journal's `next_usn` as queried at the start, so a run is a
//!   snapshot of a known range, and what happens while it reads (its own writes included, when the run
//!   directory is on the observed volume) belongs to the next run.
//! - A failed read is a `read_error` and an `error` outcome; `ERROR_JOURNAL_ENTRY_DELETED` is a wrap, written
//!   as a `forgotten_window`, after which reading continues from the journal's new `first_usn`.
//! - A read at USN 0 is the exception: NTFS treats `StartUsn = 0` as "from the first available record", so if
//!   entries were purged since the query it skips them *without* an error (seen on Windows 11 build 26300; any
//!   non-zero purged USN gives 1181). A run reads from 0 on a fresh journal, or when resuming after a run that
//!   saw an empty one. So whenever a read lands past `cur`, the journal is queried again; if its `first_usn` is
//!   now past `cur`, the jump is written as a `wrapped` window. USNs are not contiguous (they step by the stored
//!   record size, and pages are padded), so a jump alone proves nothing. `first_usn` only moves forward, so
//!   this cannot miss a purge; a purge just after the read can over-report one, never hide one.

use std::io;
use std::path::{Path, PathBuf};

use serde_json::{Map, Value, json};

use crate::continuity::{self, Resume};
use crate::journal::Journal;
use crate::record;
use crate::run::{self, RunWriter};
use crate::time::{filetime_to_rfc3339, filetime_to_run_id};

pub const ERROR_JOURNAL_DELETE_IN_PROGRESS: u32 = 1178;
pub const ERROR_JOURNAL_NOT_ACTIVE: u32 = 1179;
pub const ERROR_JOURNAL_ENTRY_DELETED: u32 = 1181;

/// Exit codes (CONTRACT.md, "Exit codes").
pub const EXIT_COMPLETE: i32 = 0;
pub const EXIT_PARSE_ERRORS: i32 = 2;
pub const EXIT_JOURNAL_ABSENT: i32 = 3;
pub const EXIT_OPEN_OR_QUERY: i32 = 4;
pub const EXIT_WRITE: i32 = 5;
pub const EXIT_READ: i32 = 6;

/// Where journal bytes come from.
pub trait Source {
    /// The raw output of `FSCTL_QUERY_USN_JOURNAL`, or a Win32 error code.
    fn query(&mut self) -> Result<Vec<u8>, u32>;
    /// One `FSCTL_READ_USN_JOURNAL` from `start_usn` into `out`; bytes filled, or a Win32 error code.
    fn read(&mut self, journal_id: u64, start_usn: i64, out: &mut [u8]) -> Result<usize, u32>;
    /// The system's text for a Win32 error code.
    fn message(&self, code: u32) -> String {
        format!("Win32 error {code}")
    }
}

/// Who the volume is.
#[derive(Debug, Clone)]
pub struct Identity {
    pub volume_path: String,
    pub volume_guid_path: Option<String>,
    /// 64-bit NTFS serial number.
    pub volume_serial: u64,
}

impl Identity {
    pub fn volume_key(&self) -> String {
        format!("ntfs-{:016x}", self.volume_serial)
    }
}

pub struct Options {
    pub root: PathBuf,
    pub buffer_bytes: usize,
    pub collector_version: String,
}

#[derive(Debug)]
pub struct Outcome {
    pub exit_code: i32,
    pub run_dir: PathBuf,
}

/// Perform one run. `now` returns the current time as a FILETIME (injected so tests control run ids).
/// `Err` only when the run directory can't be written (exit code 5).
pub fn run<S: Source>(src: &mut S, id: &Identity, opts: &Options, now: &mut dyn FnMut() -> i64) -> io::Result<Outcome> {
    let started = now();
    let started_utc = filetime_to_rfc3339(started);
    let run_id = filetime_to_run_id(started);
    let volume_key = id.volume_key();
    let volume_dir = opts.root.join(&volume_key);
    let (resume, skipped) = run::find_resume(&volume_dir)?;
    let mut w = RunWriter::create(&volume_dir, &run_id, &volume_key)?;
    let run_dir = w.dir().to_path_buf();

    let mut start_fields = obj(json!({
        "collector_version": opts.collector_version,
        "volume_path": id.volume_path,
        "volume_guid_path": id.volume_guid_path,
        "volume_serial": format!("{:016x}", id.volume_serial),
        "resume_from": resume.as_ref().map(|r| json!({
            "run_id": r.run_id, "journal_id": r.journal_id.to_string(), "next_usn": r.next_usn.to_string()
        })),
        "skipped_runs": skipped.iter().map(|s| json!({"run_id": s.run_id, "why": s.why})).collect::<Vec<_>>(),
    }));

    // Query the journal.
    let journal = match src.query() {
        Ok(bytes) => Journal::from_bytes(&bytes).map_err(|m| (None, m)),
        Err(code) => Err((Some(code), src.message(code))),
    };
    let j = match journal {
        Ok(j) => j,
        Err((code, message)) => {
            start_fields.insert("journal".into(), Value::Null);
            start_fields.insert("start_usn".into(), Value::Null);
            w.write("run_start", start_fields)?;
            let absent = matches!(code, Some(ERROR_JOURNAL_NOT_ACTIVE | ERROR_JOURNAL_DELETE_IN_PROGRESS));
            if absent {
                let fw = continuity::journal_absent(resume.as_ref(), &filetime_to_rfc3339(now()), code.unwrap());
                w.write("forgotten_window", fw.to_map())?;
            }
            w.write("read_error", read_error("query", code, &message, None, None, None))?;
            return end(w, now, &started_utc, None, None, None, None, "error", run_dir.clone(), if absent {
                EXIT_JOURNAL_ABSENT
            } else {
                EXIT_OPEN_OR_QUERY
            });
        }
    };

    let plan = continuity::plan(resume.as_ref(), &j, &started_utc);
    start_fields.insert("journal".into(), j.to_json());
    start_fields.insert("start_usn".into(), json!(plan.start_usn.to_string()));
    w.write("run_start", start_fields)?;
    for fw in &plan.windows {
        w.write("forgotten_window", fw.to_map())?;
    }

    // Read up to the journal's next USN as it stood at the start.
    let bound = j.next_usn;
    let mut cur = plan.start_usn;
    let mut buf = vec![0u8; opts.buffer_bytes.max(4096)];
    let mut last_ts: Option<String> = None;
    let mut parse_errors = 0u32;
    let mut failed = false;
    while cur < bound {
        match src.read(j.usn_journal_id, cur, &mut buf) {
            Err(ERROR_JOURNAL_ENTRY_DELETED) => {
                // Wrapped past `cur`: say so, then carry on from wherever the journal now begins.
                let j2 = match requery(src) {
                    Ok(j2) => j2,
                    Err((code, message)) => {
                        w.write("read_error", read_error("query", code, &message, Some(cur), None, None))?;
                        failed = true;
                        break;
                    }
                };
                if j2.usn_journal_id != j.usn_journal_id || j2.first_usn <= cur {
                    let message = format!(
                        "read at USN {cur} reported the entry deleted, but the journal (id {}, first USN {}) gives no way forward",
                        j2.usn_journal_id, j2.first_usn
                    );
                    w.write("read_error", read_error("read", Some(ERROR_JOURNAL_ENTRY_DELETED), &message, Some(cur), None, None))?;
                    failed = true;
                    break;
                }
                let after = last_ts.clone().or_else(|| resume.as_ref().map(Resume::bounded_after));
                let detail = format!(
                    "read at USN {cur} failed with Win32 error {ERROR_JOURNAL_ENTRY_DELETED}; the journal now starts at {}",
                    j2.first_usn
                );
                let fw = continuity::wrapped_during_read(cur, j2.first_usn, &j2, after, &filetime_to_rfc3339(now()), detail);
                w.write("forgotten_window", fw.to_map())?;
                cur = j2.first_usn;
            }
            Err(code) => {
                w.write("read_error", read_error("read", Some(code), &src.message(code), Some(cur), None, None))?;
                failed = true;
                break;
            }
            Ok(n) => {
                let decoded = match record::decode_buffer(&buf[..n]) {
                    Ok(d) => d,
                    Err(e) => {
                        w.write("read_error", read_error("parse", None, &e.message, Some(cur), Some(e.offset), Some(&e.remainder)))?;
                        failed = true;
                        break;
                    }
                };
                // Where the read actually landed: the first record's USN, or for an empty read the next USN.
                let landed = decoded
                    .records
                    .first()
                    .and_then(|r| r.get("usn"))
                    .and_then(Value::as_str)
                    .and_then(|s| s.parse::<i64>().ok())
                    .unwrap_or(decoded.next_usn);
                if landed > cur {
                    match requery(src) {
                        Ok(j2) if j2.usn_journal_id == j.usn_journal_id && j2.first_usn > cur => {
                            let after = last_ts.clone().or_else(|| resume.as_ref().map(Resume::bounded_after));
                            let detail = format!(
                                "read at USN {cur} succeeded but returned entries from USN {landed}, and the journal now \
                                 starts at {}: entries from {cur} were purged during this run (no Win32 error was reported)",
                                j2.first_usn
                            );
                            let fw = continuity::wrapped_during_read(cur, landed, &j2, after, &filetime_to_rfc3339(now()), detail);
                            w.write("forgotten_window", fw.to_map())?;
                        }
                        Ok(j2) if j2.usn_journal_id != j.usn_journal_id => {
                            let message = format!(
                                "journal id changed from {} to {} during this run",
                                j.usn_journal_id, j2.usn_journal_id
                            );
                            w.write("read_error", read_error("read", None, &message, Some(cur), None, None))?;
                            failed = true;
                            break;
                        }
                        Ok(_) => {} // the jump is padding: nothing at or after `cur` was purged
                        Err((code, message)) => {
                            w.write("read_error", read_error("query", code, &message, Some(cur), None, None))?;
                            failed = true;
                            break;
                        }
                    }
                }
                // A buffer can run past the bound: records at or after it belong to the next run.
                let mut reached_bound = false;
                for r in decoded.records {
                    if usn_of(&r).is_some_and(|u| u >= bound) {
                        reached_bound = true;
                        break;
                    }
                    if let Some(ts) = r.get("timestamp_utc").and_then(Value::as_str) {
                        last_ts = Some(ts.to_string());
                    }
                    w.write("usn_record", r)?;
                }
                if reached_bound {
                    cur = bound;
                    break;
                }
                if let Some(e) = decoded.error {
                    parse_errors += 1;
                    w.write("read_error", read_error("parse", None, &e.message, Some(cur), Some(e.offset), Some(&e.remainder)))?;
                }
                if decoded.next_usn <= cur {
                    if n > 8 {
                        let message = format!("read at USN {cur} returned {n} bytes but next USN {} does not advance", decoded.next_usn);
                        w.write("read_error", read_error("read", None, &message, Some(cur), None, None))?;
                        failed = true;
                    }
                    break;
                }
                cur = decoded.next_usn;
                if n <= 8 {
                    break;
                }
            }
        }
    }

    let (outcome, code) = if failed {
        ("error", EXIT_READ)
    } else if parse_errors > 0 {
        ("complete", EXIT_PARSE_ERRORS)
    } else {
        ("complete", EXIT_COMPLETE)
    };
    // The closing query is informational: if it fails, that is a recorded fact, but every record in the range
    // was already read, so it changes neither the outcome nor the exit code.
    let end_journal = match requery(src) {
        Ok(j) => Some(j),
        Err((code, message)) => {
            w.write("read_error", read_error("query", code, &message, None, None, None))?;
            None
        }
    };
    end(w, now, &started_utc, end_journal.as_ref(), Some(j.usn_journal_id), Some((plan.start_usn, cur)), last_ts, outcome, run_dir, code)
}

fn usn_of(r: &Map<String, Value>) -> Option<i64> {
    r.get("usn").and_then(Value::as_str).and_then(|s| s.parse().ok())
}

/// Query the journal again mid-run.
fn requery<S: Source>(src: &mut S) -> Result<Journal, (Option<u32>, String)> {
    let bytes = src.query().map_err(|c| (Some(c), src.message(c)))?;
    Journal::from_bytes(&bytes).map_err(|m| (None, m))
}

#[allow(clippy::too_many_arguments)]
fn end(
    mut w: RunWriter,
    now: &mut dyn FnMut() -> i64,
    started_utc: &str,
    end_journal: Option<&Journal>,
    journal_id: Option<u64>,
    usns: Option<(i64, i64)>,
    last_ts: Option<String>,
    outcome: &str,
    run_dir: PathBuf,
    exit_code: i32,
) -> io::Result<Outcome> {
    let next_usn = usns.map(|(_, n)| n.to_string());
    w.write(
        "run_end",
        obj(json!({
            "journal": end_journal.map(Journal::to_json),
            "next_usn": next_usn,
            "last_record_timestamp_utc": last_ts,
            "outcome": outcome,
        })),
    )?;
    w.finish(obj(json!({
        "collector_version": env!("CARGO_PKG_VERSION"),
        "started_utc": started_utc,
        "finished_utc": filetime_to_rfc3339(now()),
        "outcome": outcome,
        "journal_id": journal_id.map(|j| j.to_string()),
        "start_usn": usns.map(|(s, _)| s.to_string()),
        "next_usn": next_usn,
        "last_record_timestamp_utc": last_ts,
    })))?;
    Ok(Outcome { exit_code, run_dir })
}

fn read_error(
    stage: &str,
    code: Option<u32>,
    message: &str,
    at_usn: Option<i64>,
    offset: Option<usize>,
    remainder: Option<&[u8]>,
) -> Map<String, Value> {
    use base64::Engine;
    obj(json!({
        "stage": stage,
        "win32_error": code,
        "message": message,
        "at_usn": at_usn.map(|u| u.to_string()),
        "offset": offset,
        "raw_b64": remainder.map(|r| base64::engine::general_purpose::STANDARD.encode(r)),
    }))
}

fn obj(v: Value) -> Map<String, Value> {
    match v {
        Value::Object(m) => m,
        _ => unreachable!("obj() is only called with json!({{...}})"),
    }
}

/// The directory runs for `id` go in.
pub fn volume_dir(root: &Path, id: &Identity) -> PathBuf {
    root.join(id.volume_key())
}
