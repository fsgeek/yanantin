//! Does NTFS check the privilege for `FSCTL_READ_USN_JOURNAL` when the volume handle is opened, or on each call?
//!
//! Two roles, two processes:
//!   usn-handle-probe wait <rendezvous-file>         unelevated: proves it can't open the volume itself, then waits
//!                                                   for a handle value in <rendezvous-file> and reads the journal
//!                                                   through it.
//!   usn-handle-probe give <pid> <rendezvous-file>   elevated (sudo): opens \\.\C: GENERIC_READ, duplicates the
//!                                                   handle into <pid>, writes the value, exits.
//!
//! Read-only throughout (rule 7): GENERIC_READ, and only QUERY and READ control codes. Prints facts, decides nothing.

#[cfg(not(windows))]
fn main() {
    eprintln!("Windows only");
    std::process::exit(64);
}

#[cfg(windows)]
fn main() {
    use std::ptr::{null, null_mut};
    use windows_sys::Win32::Foundation::*;
    use windows_sys::Win32::Security::{GetTokenInformation, TOKEN_ELEVATION, TOKEN_QUERY, TokenElevation};
    use windows_sys::Win32::Storage::FileSystem::*;
    use windows_sys::Win32::System::IO::DeviceIoControl;
    use windows_sys::Win32::System::Ioctl::*;
    use windows_sys::Win32::System::Threading::*;

    fn wide(s: &str) -> Vec<u16> {
        s.encode_utf16().chain(std::iter::once(0)).collect()
    }
    fn elevated() -> bool {
        unsafe {
            let mut tok: HANDLE = null_mut();
            if OpenProcessToken(GetCurrentProcess(), TOKEN_QUERY, &mut tok) == 0 {
                return false;
            }
            let mut e = TOKEN_ELEVATION { TokenIsElevated: 0 };
            let mut n = 0u32;
            let ok = GetTokenInformation(tok, TokenElevation, (&mut e as *mut TOKEN_ELEVATION).cast(),
                size_of::<TOKEN_ELEVATION>() as u32, &mut n);
            CloseHandle(tok);
            ok != 0 && e.TokenIsElevated != 0
        }
    }
    fn open_c() -> Result<HANDLE, u32> {
        let w = wide(r"\\.\C:");
        let h = unsafe { CreateFileW(w.as_ptr(), GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE, null(),
            OPEN_EXISTING, 0, null_mut()) };
        if h == INVALID_HANDLE_VALUE { Err(unsafe { GetLastError() }) } else { Ok(h) }
    }
    fn ioctl(h: HANDLE, code: u32, input: *const std::ffi::c_void, ilen: u32, out: &mut [u8]) -> Result<usize, u32> {
        let mut n = 0u32;
        let ok = unsafe { DeviceIoControl(h, code, input, ilen, out.as_mut_ptr().cast(), out.len() as u32, &mut n,
            null_mut()) };
        if ok == 0 { Err(unsafe { GetLastError() }) } else { Ok(n as usize) }
    }
    /// QUERY, then one READ from first_usn. Prints what happened.
    fn try_read(h: HANDLE, who: &str) {
        let mut q = [0u8; 80];
        match ioctl(h, FSCTL_QUERY_USN_JOURNAL, null(), 0, &mut q) {
            Err(e) => println!("{who}: FSCTL_QUERY_USN_JOURNAL failed: error {e}"),
            Ok(_) => {
                let jid = u64::from_le_bytes(q[0..8].try_into().unwrap());
                let first = i64::from_le_bytes(q[8..16].try_into().unwrap());
                println!("{who}: query ok, journal_id {jid}, first_usn {first}");
                let input = READ_USN_JOURNAL_DATA_V1 { StartUsn: first, ReasonMask: 0xFFFF_FFFF,
                    ReturnOnlyOnClose: 0, Timeout: 0, BytesToWaitFor: 0, UsnJournalID: jid,
                    MinMajorVersion: 2, MaxMajorVersion: 4 };
                let mut out = vec![0u8; 65536];
                match ioctl(h, FSCTL_READ_USN_JOURNAL, (&input as *const READ_USN_JOURNAL_DATA_V1).cast(),
                    size_of::<READ_USN_JOURNAL_DATA_V1>() as u32, &mut out) {
                    Err(e) => println!("{who}: FSCTL_READ_USN_JOURNAL DENIED/FAILED: error {e}"),
                    Ok(n) => println!("{who}: FSCTL_READ_USN_JOURNAL OK: {n} bytes ({} bytes of records)",
                        n.saturating_sub(8)),
                }
            }
        }
    }

    let args: Vec<String> = std::env::args().collect();
    match args.get(1).map(String::as_str) {
        Some("wait") if args.len() == 3 => {
            let file = &args[2];
            let _ = std::fs::remove_file(file);
            println!("wait: pid {}, elevated {}", std::process::id(), elevated());
            match open_c() {
                Ok(h) => { println!("wait: CONTROL FAILED, opened \\\\.\\C: itself; probe is meaningless"); unsafe { CloseHandle(h) }; }
                Err(e) => println!("wait: control: own open of \\\\.\\C: refused, error {e} (expected 5)"),
            }
            println!("wait: waiting for {file}");
            let value = loop {
                if let Ok(s) = std::fs::read_to_string(file) {
                    if let Ok(v) = s.trim().parse::<usize>() { break v; }
                }
                std::thread::sleep(std::time::Duration::from_millis(250));
            };
            println!("wait: received handle value {value}");
            let h = value as HANDLE;
            try_read(h, "wait (unelevated, duplicated handle)");
            unsafe { CloseHandle(h) };
        }
        Some("give") if args.len() == 4 => {
            let pid: u32 = args[2].parse().expect("pid");
            let file = &args[3];
            let mut log = format!("give: elevated {}\n", elevated());
            let h = match open_c() { Ok(h) => h, Err(e) => { log += &format!("give: open failed {e}\n"); std::fs::write(format!("{file}.give.log"), log).ok(); std::process::exit(1) } };
            let target = unsafe { OpenProcess(PROCESS_DUP_HANDLE, 0, pid) };
            if target.is_null() { log += &format!("give: OpenProcess failed {}\n", unsafe { GetLastError() }); std::fs::write(format!("{file}.give.log"), log).ok(); std::process::exit(1); }
            let mut remote: HANDLE = null_mut();
            let ok = unsafe { DuplicateHandle(GetCurrentProcess(), h, target, &mut remote, 0, 0, DUPLICATE_SAME_ACCESS) };
            if ok == 0 { log += &format!("give: DuplicateHandle failed {}\n", unsafe { GetLastError() }); std::fs::write(format!("{file}.give.log"), log).ok(); std::process::exit(1); }
            log += &format!("give: duplicated into pid {pid} as {}\n", remote as usize);
            std::fs::write(format!("{file}.give.log"), &log).ok();
            std::fs::write(file, format!("{}", remote as usize)).expect("write rendezvous");
            unsafe { CloseHandle(target); CloseHandle(h) };
        }
        _ => { eprintln!("usage: usn-handle-probe wait <file> | give <pid> <file>"); std::process::exit(64) }
    }
}
