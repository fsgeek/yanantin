//! Names for the documented bits of the USN record's bit fields.
//!
//! Contract: each bit field is written three ways: the raw number, `<name>_flags` (the documented names of
//! the set bits, in ascending bit order), and `<name>_unknown_bits` (the set bits with no name here). A bit
//! Microsoft adds later is therefore never lost; it shows up in `_unknown_bits` until this table learns it.

/// `USN_REASON_*` (winioctl.h).
pub const REASON: &[(u32, &str)] = &[
    (0x0000_0001, "DATA_OVERWRITE"),
    (0x0000_0002, "DATA_EXTEND"),
    (0x0000_0004, "DATA_TRUNCATION"),
    (0x0000_0010, "NAMED_DATA_OVERWRITE"),
    (0x0000_0020, "NAMED_DATA_EXTEND"),
    (0x0000_0040, "NAMED_DATA_TRUNCATION"),
    (0x0000_0100, "FILE_CREATE"),
    (0x0000_0200, "FILE_DELETE"),
    (0x0000_0400, "EA_CHANGE"),
    (0x0000_0800, "SECURITY_CHANGE"),
    (0x0000_1000, "RENAME_OLD_NAME"),
    (0x0000_2000, "RENAME_NEW_NAME"),
    (0x0000_4000, "INDEXABLE_CHANGE"),
    (0x0000_8000, "BASIC_INFO_CHANGE"),
    (0x0001_0000, "HARD_LINK_CHANGE"),
    (0x0002_0000, "COMPRESSION_CHANGE"),
    (0x0004_0000, "ENCRYPTION_CHANGE"),
    (0x0008_0000, "OBJECT_ID_CHANGE"),
    (0x0010_0000, "REPARSE_POINT_CHANGE"),
    (0x0020_0000, "STREAM_CHANGE"),
    (0x0040_0000, "TRANSACTED_CHANGE"),
    (0x0080_0000, "INTEGRITY_CHANGE"),
    (0x0100_0000, "DESIRED_STORAGE_CLASS_CHANGE"),
    (0x8000_0000, "CLOSE"),
];

/// `USN_SOURCE_*` (winioctl.h).
pub const SOURCE_INFO: &[(u32, &str)] = &[
    (0x0000_0001, "DATA_MANAGEMENT"),
    (0x0000_0002, "AUXILIARY_DATA"),
    (0x0000_0004, "REPLICATION_MANAGEMENT"),
    (0x0000_0008, "CLIENT_REPLICATION_MANAGEMENT"),
];

/// `FILE_ATTRIBUTE_*` (winnt.h). 0x40000 has two documented names, and both are listed.
pub const FILE_ATTRIBUTES: &[(u32, &str)] = &[
    (0x0000_0001, "READONLY"),
    (0x0000_0002, "HIDDEN"),
    (0x0000_0004, "SYSTEM"),
    (0x0000_0010, "DIRECTORY"),
    (0x0000_0020, "ARCHIVE"),
    (0x0000_0040, "DEVICE"),
    (0x0000_0080, "NORMAL"),
    (0x0000_0100, "TEMPORARY"),
    (0x0000_0200, "SPARSE_FILE"),
    (0x0000_0400, "REPARSE_POINT"),
    (0x0000_0800, "COMPRESSED"),
    (0x0000_1000, "OFFLINE"),
    (0x0000_2000, "NOT_CONTENT_INDEXED"),
    (0x0000_4000, "ENCRYPTED"),
    (0x0000_8000, "INTEGRITY_STREAM"),
    (0x0001_0000, "VIRTUAL"),
    (0x0002_0000, "NO_SCRUB_DATA"),
    (0x0004_0000, "EA"),
    (0x0004_0000, "RECALL_ON_OPEN"),
    (0x0008_0000, "PINNED"),
    (0x0010_0000, "UNPINNED"),
    (0x0040_0000, "RECALL_ON_DATA_ACCESS"),
    (0x2000_0000, "STRICTLY_SEQUENTIAL"),
];

/// Decode `value` against `table`: the names of its set bits, and the set bits no entry names.
pub fn decode(value: u32, table: &[(u32, &'static str)]) -> (Vec<&'static str>, u32) {
    let mut names = Vec::new();
    let mut known = 0u32;
    for &(bit, name) in table {
        if value & bit != 0 {
            names.push(name);
            known |= bit;
        }
    }
    (names, value & !known)
}
