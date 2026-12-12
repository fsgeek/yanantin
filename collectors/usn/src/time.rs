//! Time conversions, with no dependency on the platform clock beyond `SystemTime`.
//!
//! Contract: times are written as the raw FILETIME (100 ns ticks since 1601-01-01 UTC, a decimal string) and
//! as RFC 3339 UTC with all 7 fractional digits, e.g. `2026-12-12T21:04:05.1234567Z`.

use std::time::{SystemTime, UNIX_EPOCH};

/// FILETIME ticks between 1601-01-01 and 1970-01-01.
const FILETIME_UNIX_OFFSET: i64 = 116_444_736_000_000_000;
const TICKS_PER_SECOND: i64 = 10_000_000;

/// RFC 3339 UTC with 7 fractional digits for a FILETIME (any i64, including values before 1970).
pub fn filetime_to_rfc3339(filetime: i64) -> String {
    let ticks = filetime as i128 - FILETIME_UNIX_OFFSET as i128;
    let secs = ticks.div_euclid(TICKS_PER_SECOND as i128) as i64;
    let frac = ticks.rem_euclid(TICKS_PER_SECOND as i128) as u32;
    format_unix(secs, frac)
}

/// The current time as a FILETIME.
pub fn now_filetime() -> i64 {
    system_time_to_filetime(SystemTime::now())
}

pub fn system_time_to_filetime(t: SystemTime) -> i64 {
    match t.duration_since(UNIX_EPOCH) {
        Ok(d) => FILETIME_UNIX_OFFSET + d.as_secs() as i64 * TICKS_PER_SECOND + (d.subsec_nanos() / 100) as i64,
        Err(e) => {
            let d = e.duration();
            FILETIME_UNIX_OFFSET - d.as_secs() as i64 * TICKS_PER_SECOND - (d.subsec_nanos() / 100) as i64
        }
    }
}

/// `YYYYMMDDTHHMMSSZ` for a FILETIME: the run id format, which sorts in time order.
pub fn filetime_to_run_id(filetime: i64) -> String {
    let s = filetime_to_rfc3339(filetime);
    // "YYYY-MM-DDTHH:MM:SS.fffffffZ" -> "YYYYMMDDTHHMMSSZ"
    format!("{}{}{}T{}{}{}Z", &s[0..4], &s[5..7], &s[8..10], &s[11..13], &s[14..16], &s[17..19])
}

fn format_unix(secs: i64, frac_ticks: u32) -> String {
    let days = secs.div_euclid(86_400);
    let sod = secs.rem_euclid(86_400);
    let (y, m, d) = civil_from_days(days);
    format!(
        "{:04}-{:02}-{:02}T{:02}:{:02}:{:02}.{:07}Z",
        y,
        m,
        d,
        sod / 3600,
        (sod % 3600) / 60,
        sod % 60,
        frac_ticks
    )
}

/// Days since 1970-01-01 to a proleptic Gregorian date (Howard Hinnant's algorithm).
fn civil_from_days(z: i64) -> (i64, u32, u32) {
    let z = z + 719_468;
    let era = z.div_euclid(146_097);
    let doe = z.rem_euclid(146_097);
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = (doy - (153 * mp + 2) / 5 + 1) as u32;
    let m = if mp < 10 { mp + 3 } else { mp - 9 } as u32;
    (if m <= 2 { y + 1 } else { y }, m, d)
}
