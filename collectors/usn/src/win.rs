//! The only code that touches Windows: open a volume read-only, ask about it, and read journal bytes.
//!
//! Deliberately thin. Every call here is one `DeviceIoControl` (or one lookup) that hands raw bytes back
//! to the pure code in `journal`, `record` and `continuity`. Nothing here writes, creates or changes anything:
//! the volume is opened `GENERIC_READ`, and the only control codes used are QUERY and READ.
//!
//! Errors are Win32 error codes (`u32`), recorded by the caller as `read_error` facts.

use std::ffi::c_void;
use std::ptr::{null, null_mut};

use windows_sys::Win32::Foundation::{CloseHandle, GENERIC_READ, GetLastError, HANDLE, INVALID_HANDLE_VALUE};
use windows_sys::Win32::Storage::FileSystem::{
    CreateFileW, FILE_SHARE_READ, FILE_SHARE_WRITE, GetVolumeNameForVolumeMountPointW, OPEN_EXISTING,
};
use windows_sys::Win32::System::IO::DeviceIoControl;
use windows_sys::Win32::System::Ioctl::{
    FSCTL_GET_NTFS_VOLUME_DATA, FSCTL_QUERY_USN_JOURNAL, FSCTL_READ_USN_JOURNAL, READ_USN_JOURNAL_DATA_V1,
};

pub const ERROR_HANDLE_EOF: u32 = 38;

/// An open volume handle, closed on drop.
pub struct Volume {
    handle: HANDLE,
    /// What was opened, e.g. `\\.\C:`.
    pub path: String,
}

impl Drop for Volume {
    fn drop(&mut self) {
        unsafe { CloseHandle(self.handle) };
    }
}

fn wide(s: &str) -> Vec<u16> {
    s.encode_utf16().chain(std::iter::once(0)).collect()
}

/// The system's text for a Win32 error code.
pub fn error_message(code: u32) -> String {
    std::io::Error::from_raw_os_error(code as i32).to_string()
}

/// Open drive `letter` (e.g. `'C'`) for reading only.
pub fn open_volume(letter: char) -> Result<Volume, u32> {
    let path = format!(r"\\.\{}:", letter.to_ascii_uppercase());
    let w = wide(&path);
    let handle = unsafe {
        CreateFileW(w.as_ptr(), GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE, null(), OPEN_EXISTING, 0, null_mut())
    };
    if handle == INVALID_HANDLE_VALUE {
        return Err(unsafe { GetLastError() });
    }
    Ok(Volume { handle, path })
}

/// `\\?\Volume{...}\` for drive `letter`, if Windows has one.
pub fn volume_guid_path(letter: char) -> Option<String> {
    let root = wide(&format!("{}:\\", letter.to_ascii_uppercase()));
    let mut buf = [0u16; 64];
    let ok = unsafe { GetVolumeNameForVolumeMountPointW(root.as_ptr(), buf.as_mut_ptr(), buf.len() as u32) };
    if ok == 0 {
        return None;
    }
    let end = buf.iter().position(|&c| c == 0).unwrap_or(buf.len());
    Some(String::from_utf16_lossy(&buf[..end]))
}

impl Volume {
    /// One `DeviceIoControl` with an input struct (or none) into a byte buffer; returns the bytes written.
    fn ioctl(&self, code: u32, input: *const c_void, input_len: u32, out: &mut [u8]) -> Result<usize, u32> {
        let mut returned = 0u32;
        let ok = unsafe {
            DeviceIoControl(
                self.handle,
                code,
                input,
                input_len,
                out.as_mut_ptr().cast(),
                out.len() as u32,
                &mut returned,
                null_mut(),
            )
        };
        if ok == 0 {
            return Err(unsafe { GetLastError() });
        }
        Ok(returned as usize)
    }

    /// The 64-bit NTFS volume serial number (`NTFS_VOLUME_DATA_BUFFER.VolumeSerialNumber`).
    pub fn ntfs_serial(&self) -> Result<u64, u32> {
        let mut out = [0u8; 256];
        let n = self.ioctl(FSCTL_GET_NTFS_VOLUME_DATA, null(), 0, &mut out)?;
        if n < 8 {
            return Err(ERROR_HANDLE_EOF);
        }
        Ok(u64::from_le_bytes(out[0..8].try_into().unwrap()))
    }

    /// The raw bytes of `FSCTL_QUERY_USN_JOURNAL` (up to `USN_JOURNAL_DATA_V2`, 80 bytes).
    pub fn query_journal(&self) -> Result<Vec<u8>, u32> {
        let mut out = [0u8; 80];
        let n = self.ioctl(FSCTL_QUERY_USN_JOURNAL, null(), 0, &mut out)?;
        Ok(out[..n].to_vec())
    }

    /// One `FSCTL_READ_USN_JOURNAL` from `start_usn`: every reason, no waiting, record versions 2 to 4.
    /// Returns how many bytes of `out` were filled (the first 8 are the next USN).
    pub fn read_journal(&self, journal_id: u64, start_usn: i64, out: &mut [u8]) -> Result<usize, u32> {
        let input = READ_USN_JOURNAL_DATA_V1 {
            StartUsn: start_usn,
            ReasonMask: 0xFFFF_FFFF,
            ReturnOnlyOnClose: 0,
            Timeout: 0,
            BytesToWaitFor: 0,
            UsnJournalID: journal_id,
            MinMajorVersion: 2,
            MaxMajorVersion: 4,
        };
        self.ioctl(
            FSCTL_READ_USN_JOURNAL,
            (&input as *const READ_USN_JOURNAL_DATA_V1).cast(),
            size_of::<READ_USN_JOURNAL_DATA_V1>() as u32,
            out,
        )
    }
}
