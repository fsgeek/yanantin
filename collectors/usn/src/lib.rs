//! yanantin's NTFS USN Journal collector.
//!
//! Reads a volume's change journal and writes it, whole and unfiltered, as JSON Lines plus a manifest
//! (see CONTRACT.md). It only reads: it never creates, resizes or deletes a journal, never writes to a
//! volume it observes except through its own run directory, and every record it writes came from the
//! journal: there is no generated or fallback data path (tests/red_bar enforces this).
//!
//! Layout: `win` is the only Windows-specific module (behind `cfg(windows)`); everything else is pure
//! and builds and tests on any platform.

pub mod collect;
pub mod continuity;
pub mod flags;
pub mod journal;
pub mod record;
pub mod run;
pub mod time;
#[cfg(windows)]
pub mod win;
