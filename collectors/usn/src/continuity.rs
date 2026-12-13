//! Deciding where a run starts, and what was forgotten since the last one. Pure: no I/O.
//!
//! Contract (CONTRACT.md, `forgotten_window` and "Continuity"): whenever the collector cannot prove that it
//! is reading on from exactly where the previous complete run stopped, it says what was lost.

use serde_json::{Map, Value, json};

use crate::journal::Journal;

/// What the previous complete run left for this one (from its manifest).
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Resume {
    pub run_id: String,
    pub journal_id: u64,
    pub next_usn: i64,
    /// RFC 3339; `None` if that run saw no records with a timestamp.
    pub last_record_timestamp_utc: Option<String>,
    /// RFC 3339.
    pub finished_utc: String,
}

impl Resume {
    /// The latest time known to be before anything this run might have missed.
    pub fn bounded_after(&self) -> String {
        self.last_record_timestamp_utc.clone().unwrap_or_else(|| self.finished_utc.clone())
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Reason {
    BeforeFirstRun,
    JournalRecreated,
    Wrapped,
    JournalAbsent,
    ResumeBeyondJournal,
}

impl Reason {
    pub fn as_str(&self) -> &'static str {
        match self {
            Reason::BeforeFirstRun => "before_first_run",
            Reason::JournalRecreated => "journal_recreated",
            Reason::Wrapped => "wrapped",
            Reason::JournalAbsent => "journal_absent",
            Reason::ResumeBeyondJournal => "resume_beyond_journal",
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ForgottenWindow {
    pub reason: Reason,
    pub from_usn: Option<i64>,
    pub to_usn: Option<i64>,
    pub old_journal_id: Option<u64>,
    pub new_journal_id: Option<u64>,
    pub bounded_after: Option<String>,
    pub bounded_before: String,
    pub detail: String,
}

impl ForgottenWindow {
    /// The record's fields, without the run-level ones.
    pub fn to_map(&self) -> Map<String, Value> {
        let v = json!({
            "reason": self.reason.as_str(),
            "from_usn": self.from_usn.map(|u| u.to_string()),
            "to_usn": self.to_usn.map(|u| u.to_string()),
            "old_journal_id": self.old_journal_id.map(|u| u.to_string()),
            "new_journal_id": self.new_journal_id.map(|u| u.to_string()),
            "bounded_after": self.bounded_after,
            "bounded_before": self.bounded_before,
            "detail": self.detail,
        });
        match v {
            Value::Object(m) => m,
            _ => unreachable!(),
        }
    }
}

/// Where to start reading, and the windows to record before the first record.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Plan {
    pub start_usn: i64,
    pub windows: Vec<ForgottenWindow>,
}

/// Plan a run from the previous complete run (if any) and the journal as queried at this run's start.
///
/// - No previous run: `before_first_run`, from nothing to `first_usn`; start at `first_usn`.
/// - Journal id changed: `journal_recreated`, from the previous `next_usn` to `first_usn`; start at `first_usn`.
/// - Same id, previous `next_usn` < `first_usn`: `wrapped`, from the previous `next_usn` to `first_usn`;
///   start at `first_usn`.
/// - Same id, previous `next_usn` > the journal's `next_usn`: `resume_beyond_journal` (the journal claims to
///   be behind a point already read; continuity can't be proven); start at `first_usn`.
/// - Otherwise: no window; start at the previous `next_usn`.
pub fn plan(prev: Option<&Resume>, j: &Journal, run_started_utc: &str) -> Plan {
    let window = |reason, from: Option<i64>, old: Option<u64>, after: Option<String>, detail: String| ForgottenWindow {
        reason,
        from_usn: from,
        to_usn: Some(j.first_usn),
        old_journal_id: old,
        new_journal_id: Some(j.usn_journal_id),
        bounded_after: after,
        bounded_before: run_started_utc.to_string(),
        detail,
    };
    let Some(p) = prev else {
        return Plan {
            start_usn: j.first_usn,
            windows: vec![window(
                Reason::BeforeFirstRun,
                None,
                None,
                None,
                "no previous complete run on this volume; nothing before the journal's first USN was observed".into(),
            )],
        };
    };
    let restart = |reason, detail: String| Plan {
        start_usn: j.first_usn,
        windows: vec![window(reason, Some(p.next_usn), Some(p.journal_id), Some(p.bounded_after()), detail)],
    };
    if p.journal_id != j.usn_journal_id {
        return restart(
            Reason::JournalRecreated,
            format!("journal id changed from {} to {} since run {}", p.journal_id, j.usn_journal_id, p.run_id),
        );
    }
    if p.next_usn < j.first_usn {
        return restart(
            Reason::Wrapped,
            format!("run {} stopped at USN {}; the journal now starts at {}", p.run_id, p.next_usn, j.first_usn),
        );
    }
    if p.next_usn > j.next_usn {
        return restart(
            Reason::ResumeBeyondJournal,
            format!("run {} stopped at USN {}, beyond the journal's next USN {}", p.run_id, p.next_usn, j.next_usn),
        );
    }
    Plan { start_usn: p.next_usn, windows: vec![] }
}

/// The journal wrapped past `from_usn` while this run was reading. Two ways this is seen: a read fails with
/// `ERROR_JOURNAL_ENTRY_DELETED`, or a read at USN 0 *succeeds* but NTFS has silently skipped the purged
/// entries and returns records from `to_usn` on (`StartUsn = 0` means "first available record"). `j` is the
/// journal queried again after the read.
pub fn wrapped_during_read(
    from_usn: i64,
    to_usn: i64,
    j: &Journal,
    bounded_after: Option<String>,
    now_utc: &str,
    detail: String,
) -> ForgottenWindow {
    ForgottenWindow {
        reason: Reason::Wrapped,
        from_usn: Some(from_usn),
        to_usn: Some(to_usn),
        old_journal_id: Some(j.usn_journal_id),
        new_journal_id: Some(j.usn_journal_id),
        bounded_after,
        bounded_before: now_utc.to_string(),
        detail,
    }
}

/// The journal is not there to read (`ERROR_JOURNAL_NOT_ACTIVE` or `ERROR_JOURNAL_DELETE_IN_PROGRESS`).
pub fn journal_absent(prev: Option<&Resume>, now_utc: &str, win32_error: u32) -> ForgottenWindow {
    ForgottenWindow {
        reason: Reason::JournalAbsent,
        from_usn: prev.map(|p| p.next_usn),
        to_usn: None,
        old_journal_id: prev.map(|p| p.journal_id),
        new_journal_id: None,
        bounded_after: prev.map(|p| p.bounded_after()),
        bounded_before: now_utc.to_string(),
        detail: format!("journal query failed with Win32 error {win32_error}; no journal to read"),
    }
}
