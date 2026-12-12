//! The journal's own state: the output of `FSCTL_QUERY_USN_JOURNAL`, decoded from bytes.
//!
//! Contract (CONTRACT.md, `run_start.journal`): `USN_JOURNAL_DATA_V0` is 56 bytes, V1 adds the supported
//! major versions (64 with padding), V2 adds flags and range tracking (80). Fields a shorter answer lacks are
//! written as `null`.

use serde_json::{Value, json};

use crate::record::{i64_at, u16_at, u32_at, u64_at};

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Journal {
    pub usn_journal_id: u64,
    pub first_usn: i64,
    pub next_usn: i64,
    pub lowest_valid_usn: i64,
    pub max_usn: i64,
    pub maximum_size: u64,
    pub allocation_delta: u64,
    /// V1 and later.
    pub min_supported_major_version: Option<u16>,
    pub max_supported_major_version: Option<u16>,
    /// V2 only.
    pub flags: Option<u32>,
    pub range_track_chunk_size: Option<u64>,
    pub range_track_file_size_threshold: Option<i64>,
}

impl Journal {
    /// Decode the bytes the query returned. `Err` if fewer than the 56 bytes of V0.
    pub fn from_bytes(b: &[u8]) -> Result<Journal, String> {
        if b.len() < 56 {
            return Err(format!("journal query returned {} bytes, fewer than USN_JOURNAL_DATA_V0 (56)", b.len()));
        }
        let v1 = b.len() >= 60;
        let v2 = b.len() >= 80;
        Ok(Journal {
            usn_journal_id: u64_at(b, 0),
            first_usn: i64_at(b, 8),
            next_usn: i64_at(b, 16),
            lowest_valid_usn: i64_at(b, 24),
            max_usn: i64_at(b, 32),
            maximum_size: u64_at(b, 40),
            allocation_delta: u64_at(b, 48),
            min_supported_major_version: v1.then(|| u16_at(b, 56)),
            max_supported_major_version: v1.then(|| u16_at(b, 58)),
            flags: v2.then(|| u32_at(b, 60)),
            range_track_chunk_size: v2.then(|| u64_at(b, 64)),
            range_track_file_size_threshold: v2.then(|| i64_at(b, 72)),
        })
    }

    pub fn to_json(&self) -> Value {
        json!({
            "usn_journal_id": self.usn_journal_id.to_string(),
            "first_usn": self.first_usn.to_string(),
            "next_usn": self.next_usn.to_string(),
            "lowest_valid_usn": self.lowest_valid_usn.to_string(),
            "max_usn": self.max_usn.to_string(),
            "maximum_size": self.maximum_size.to_string(),
            "allocation_delta": self.allocation_delta.to_string(),
            "min_supported_major_version": self.min_supported_major_version,
            "max_supported_major_version": self.max_supported_major_version,
            "flags": self.flags,
            "range_track_chunk_size": self.range_track_chunk_size.map(|v| v.to_string()),
            "range_track_file_size_threshold": self.range_track_file_size_threshold.map(|v| v.to_string()),
        })
    }
}

#[cfg(all(test, windows))]
mod tests {
    use core::mem::{offset_of, size_of};
    use windows_sys::Win32::System::Ioctl::{USN_JOURNAL_DATA_V0, USN_JOURNAL_DATA_V2};

    #[test]
    fn layouts_match_windows_sys() {
        assert_eq!(size_of::<USN_JOURNAL_DATA_V0>(), 56);
        assert_eq!(offset_of!(USN_JOURNAL_DATA_V2, MinSupportedMajorVersion), 56);
        assert_eq!(offset_of!(USN_JOURNAL_DATA_V2, MaxSupportedMajorVersion), 58);
        assert_eq!(offset_of!(USN_JOURNAL_DATA_V2, Flags), 60);
        assert_eq!(offset_of!(USN_JOURNAL_DATA_V2, RangeTrackChunkSize), 64);
        assert_eq!(offset_of!(USN_JOURNAL_DATA_V2, RangeTrackFileSizeThreshold), 72);
        assert_eq!(size_of::<USN_JOURNAL_DATA_V2>(), 80);
    }
}
