//! Bytes to records: the output buffer of `FSCTL_READ_USN_JOURNAL`, decoded without any Windows API.
//!
//! Contract (CONTRACT.md, "usn_record" and "read_error"):
//! - A buffer is an 8-byte little-endian next-USN, then records back to back, each `RecordLength` bytes long.
//! - Every field the record's major version defines is named. `raw_b64` holds exactly `record_length` bytes.
//! - Major versions 2 and 3 carry a name, time and attributes; 4 carries extents. Any other major version is
//!   written with only its header fields, `raw_b64` and `undecoded: true`.
//! - A record that can't be decoded safely stops the buffer: the records before it are returned, with a
//!   `ParseError` giving the byte offset and the unparsed remainder. The caller resumes from `next_usn`.
//!
//! Byte offsets below follow `USN_RECORD_V2`, `USN_RECORD_V3` and `USN_RECORD_V4` in winioctl.h. On Windows,
//! `tests::layouts_match_windows_sys` checks them against the `windows-sys` definitions.

use base64::Engine;
use base64::engine::general_purpose::STANDARD as B64;
use serde_json::{Map, Value, json};

use crate::flags;
use crate::time::filetime_to_rfc3339;

/// One decoded buffer.
#[derive(Debug)]
pub struct Decoded {
    /// The USN the next read should start from (the buffer's first 8 bytes).
    pub next_usn: i64,
    /// Decoded records, each without the run-level fields (`schema`, `kind`, `run_id`, `volume_key`, `seq`).
    pub records: Vec<Map<String, Value>>,
    /// Set when decoding stopped before the end of the buffer.
    pub error: Option<ParseError>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ParseError {
    /// Byte offset in the buffer where decoding stopped.
    pub offset: usize,
    pub message: String,
    /// The bytes from `offset` to the end of the buffer.
    pub remainder: Vec<u8>,
}

/// Decode one `FSCTL_READ_USN_JOURNAL` output buffer (only the bytes the call returned).
///
/// Returns `Err` only when the buffer is shorter than its 8-byte next-USN; then nothing in it can be trusted.
pub fn decode_buffer(buf: &[u8]) -> Result<Decoded, ParseError> {
    if buf.len() < 8 {
        return Err(ParseError {
            offset: 0,
            message: format!("buffer of {} bytes is shorter than its 8-byte next-USN", buf.len()),
            remainder: buf.to_vec(),
        });
    }
    let next_usn = i64_at(buf, 0);
    let mut records = Vec::new();
    let mut offset = 8usize;
    while offset < buf.len() {
        match decode_record(&buf[offset..]) {
            Ok((record, len)) => {
                records.push(record);
                offset += len;
            }
            Err(message) => {
                return Ok(Decoded {
                    next_usn,
                    records,
                    error: Some(ParseError { offset, message, remainder: buf[offset..].to_vec() }),
                });
            }
        }
    }
    Ok(Decoded { next_usn, records, error: None })
}

/// Decode the record at the start of `bytes`. Returns it and its `RecordLength`.
pub fn decode_record(bytes: &[u8]) -> Result<(Map<String, Value>, usize), String> {
    if bytes.len() < 8 {
        return Err(format!("{} bytes left, fewer than a record header (8)", bytes.len()));
    }
    let len = u32_at(bytes, 0) as usize;
    let major = u16_at(bytes, 4);
    let minor = u16_at(bytes, 6);
    if len < 8 {
        return Err(format!("RecordLength {len} is smaller than a record header (8)"));
    }
    if len > bytes.len() {
        return Err(format!("RecordLength {len} runs past the end of the buffer ({} bytes left)", bytes.len()));
    }
    let rec = &bytes[..len];
    let mut m = Map::new();
    m.insert("record_length".into(), json!(len));
    m.insert("major_version".into(), json!(major));
    m.insert("minor_version".into(), json!(minor));
    m.insert("raw_b64".into(), json!(B64.encode(rec)));
    match major {
        2 => decode_v2_v3(rec, &mut m, 2)?,
        3 => decode_v2_v3(rec, &mut m, 3)?,
        4 => decode_v4(rec, &mut m)?,
        _ => {
            m.insert("undecoded".into(), json!(true));
        }
    }
    Ok((m, len))
}

/// Fixed part of each version: (minimum length to read every fixed field, name offset field position).
const V2_FIXED: usize = 60; // FileName starts at 60
const V3_FIXED: usize = 76; // FileName starts at 76
const V4_FIXED: usize = 64; // Extents start at 64

fn decode_v2_v3(rec: &[u8], m: &mut Map<String, Value>, major: u16) -> Result<(), String> {
    let fixed = if major == 2 { V2_FIXED } else { V3_FIXED };
    if rec.len() < fixed {
        return Err(format!("V{major} record of {} bytes is shorter than its fixed part ({fixed})", rec.len()));
    }
    // V3 moves everything after the two 128-bit references 16 bytes later.
    let (frn, pfrn, base) = if major == 2 {
        let frn = u64_at(rec, 8);
        let pfrn = u64_at(rec, 16);
        m.insert("mft_index".into(), json!((frn & 0x0000_FFFF_FFFF_FFFF).to_string()));
        m.insert("mft_sequence".into(), json!((frn >> 48) as u16));
        (format!("0x{frn:016x}"), format!("0x{pfrn:016x}"), 24)
    } else {
        (format!("0x{:032x}", u128_at(rec, 8)), format!("0x{:032x}", u128_at(rec, 24)), 40)
    };
    m.insert("file_reference_number".into(), json!(frn));
    m.insert("parent_file_reference_number".into(), json!(pfrn));
    let usn = i64_at(rec, base);
    let timestamp = i64_at(rec, base + 8);
    let reason = u32_at(rec, base + 16);
    let source_info = u32_at(rec, base + 20);
    let security_id = u32_at(rec, base + 24);
    let attributes = u32_at(rec, base + 28);
    let name_len = u16_at(rec, base + 32) as usize;
    let name_off = u16_at(rec, base + 34) as usize;
    m.insert("usn".into(), json!(usn.to_string()));
    m.insert("timestamp".into(), json!(timestamp.to_string()));
    m.insert("timestamp_utc".into(), json!(filetime_to_rfc3339(timestamp)));
    insert_bits(m, "reason", reason, flags::REASON);
    insert_bits(m, "source_info", source_info, flags::SOURCE_INFO);
    m.insert("security_id".into(), json!(security_id));
    insert_bits(m, "file_attributes", attributes, flags::FILE_ATTRIBUTES);
    m.insert("file_name_length".into(), json!(name_len));
    m.insert("file_name_offset".into(), json!(name_off));
    if name_len % 2 != 0 {
        return Err(format!("FileNameLength {name_len} is odd; names are UTF-16"));
    }
    if name_off < fixed || name_off + name_len > rec.len() {
        return Err(format!(
            "file name (offset {name_off}, length {name_len}) lies outside the record ({} bytes)",
            rec.len()
        ));
    }
    let units: Vec<u16> = rec[name_off..name_off + name_len]
        .chunks_exact(2)
        .map(|c| u16::from_le_bytes([c[0], c[1]]))
        .collect();
    let mut lossy = false;
    let name: String = char::decode_utf16(units)
        .map(|r| {
            r.unwrap_or_else(|_| {
                lossy = true;
                char::REPLACEMENT_CHARACTER
            })
        })
        .collect();
    m.insert("file_name".into(), json!(name));
    m.insert("file_name_lossy".into(), json!(lossy));
    Ok(())
}

fn decode_v4(rec: &[u8], m: &mut Map<String, Value>) -> Result<(), String> {
    if rec.len() < V4_FIXED {
        return Err(format!("V4 record of {} bytes is shorter than its fixed part ({V4_FIXED})", rec.len()));
    }
    m.insert("file_reference_number".into(), json!(format!("0x{:032x}", u128_at(rec, 8))));
    m.insert("parent_file_reference_number".into(), json!(format!("0x{:032x}", u128_at(rec, 24))));
    m.insert("usn".into(), json!(i64_at(rec, 40).to_string()));
    insert_bits(m, "reason", u32_at(rec, 48), flags::REASON);
    insert_bits(m, "source_info", u32_at(rec, 52), flags::SOURCE_INFO);
    m.insert("remaining_extents".into(), json!(u32_at(rec, 56)));
    let count = u16_at(rec, 60) as usize;
    let size = u16_at(rec, 62) as usize;
    m.insert("number_of_extents".into(), json!(count));
    m.insert("extent_size".into(), json!(size));
    if count > 0 && size < 16 {
        return Err(format!("ExtentSize {size} is smaller than an extent (16)"));
    }
    if V4_FIXED + count * size > rec.len() {
        return Err(format!("{count} extents of {size} bytes run past the record ({} bytes)", rec.len()));
    }
    let extents: Vec<Value> = (0..count)
        .map(|i| {
            let at = V4_FIXED + i * size;
            json!({"offset": i64_at(rec, at).to_string(), "length": i64_at(rec, at + 8).to_string()})
        })
        .collect();
    m.insert("extents".into(), Value::Array(extents));
    Ok(())
}

fn insert_bits(m: &mut Map<String, Value>, name: &str, value: u32, table: &[(u32, &'static str)]) {
    let (names, unknown) = flags::decode(value, table);
    m.insert(name.into(), json!(value));
    m.insert(format!("{name}_flags"), json!(names));
    m.insert(format!("{name}_unknown_bits"), json!(unknown));
}

pub(crate) fn u16_at(b: &[u8], at: usize) -> u16 {
    u16::from_le_bytes(b[at..at + 2].try_into().unwrap())
}
pub(crate) fn u32_at(b: &[u8], at: usize) -> u32 {
    u32::from_le_bytes(b[at..at + 4].try_into().unwrap())
}
pub(crate) fn u64_at(b: &[u8], at: usize) -> u64 {
    u64::from_le_bytes(b[at..at + 8].try_into().unwrap())
}
pub(crate) fn i64_at(b: &[u8], at: usize) -> i64 {
    i64::from_le_bytes(b[at..at + 8].try_into().unwrap())
}
pub(crate) fn u128_at(b: &[u8], at: usize) -> u128 {
    u128::from_le_bytes(b[at..at + 16].try_into().unwrap())
}

#[cfg(all(test, windows))]
mod tests {
    use core::mem::offset_of;
    use windows_sys::Win32::System::Ioctl::{USN_RECORD_V2, USN_RECORD_V3, USN_RECORD_V4};

    /// The hand-written offsets above must match Microsoft's own definitions.
    #[test]
    fn layouts_match_windows_sys() {
        assert_eq!(offset_of!(USN_RECORD_V2, FileReferenceNumber), 8);
        assert_eq!(offset_of!(USN_RECORD_V2, ParentFileReferenceNumber), 16);
        assert_eq!(offset_of!(USN_RECORD_V2, Usn), 24);
        assert_eq!(offset_of!(USN_RECORD_V2, TimeStamp), 32);
        assert_eq!(offset_of!(USN_RECORD_V2, Reason), 40);
        assert_eq!(offset_of!(USN_RECORD_V2, SourceInfo), 44);
        assert_eq!(offset_of!(USN_RECORD_V2, SecurityId), 48);
        assert_eq!(offset_of!(USN_RECORD_V2, FileAttributes), 52);
        assert_eq!(offset_of!(USN_RECORD_V2, FileNameLength), 56);
        assert_eq!(offset_of!(USN_RECORD_V2, FileNameOffset), 58);
        assert_eq!(offset_of!(USN_RECORD_V2, FileName), super::V2_FIXED);

        assert_eq!(offset_of!(USN_RECORD_V3, FileReferenceNumber), 8);
        assert_eq!(offset_of!(USN_RECORD_V3, ParentFileReferenceNumber), 24);
        assert_eq!(offset_of!(USN_RECORD_V3, Usn), 40);
        assert_eq!(offset_of!(USN_RECORD_V3, TimeStamp), 48);
        assert_eq!(offset_of!(USN_RECORD_V3, Reason), 56);
        assert_eq!(offset_of!(USN_RECORD_V3, SourceInfo), 60);
        assert_eq!(offset_of!(USN_RECORD_V3, SecurityId), 64);
        assert_eq!(offset_of!(USN_RECORD_V3, FileAttributes), 68);
        assert_eq!(offset_of!(USN_RECORD_V3, FileNameLength), 72);
        assert_eq!(offset_of!(USN_RECORD_V3, FileNameOffset), 74);
        assert_eq!(offset_of!(USN_RECORD_V3, FileName), super::V3_FIXED);

        assert_eq!(offset_of!(USN_RECORD_V4, FileReferenceNumber), 8);
        assert_eq!(offset_of!(USN_RECORD_V4, ParentFileReferenceNumber), 24);
        assert_eq!(offset_of!(USN_RECORD_V4, Usn), 40);
        assert_eq!(offset_of!(USN_RECORD_V4, Reason), 48);
        assert_eq!(offset_of!(USN_RECORD_V4, SourceInfo), 52);
        assert_eq!(offset_of!(USN_RECORD_V4, RemainingExtents), 56);
        assert_eq!(offset_of!(USN_RECORD_V4, NumberOfExtents), 60);
        assert_eq!(offset_of!(USN_RECORD_V4, ExtentSize), 62);
        assert_eq!(offset_of!(USN_RECORD_V4, Extents), super::V4_FIXED);
    }
}
