use base64::{Engine, engine::general_purpose::STANDARD};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{
    collections::BTreeMap,
    fs,
    path::{Path, PathBuf},
    sync::atomic::{AtomicU64, Ordering},
};
use yanantin_usn::collect::{self, Identity, Options, Source};

pub const KEY: &str = "ntfs-0001abcdef012345";
pub const ID: u64 = 0xfedcba9876543210;
pub const EPOCH: i64 = 116444736000000000;
pub const STAMP: i64 = EPOCH - 8765433;
pub const RECORD_TIME: &str = "1969-12-31T23:59:59.1234567Z";
pub const VERSION: &str = env!("CARGO_PKG_VERSION");

pub struct Temp(pub PathBuf);
impl Temp {
    pub fn new() -> Self {
        static SERIAL: AtomicU64 = AtomicU64::new(0);
        loop {
            let path = std::env::temp_dir().join(format!(
                "synthetic-usn-contract-{}-{}",
                std::process::id(),
                SERIAL.fetch_add(1, Ordering::Relaxed)
            ));
            match fs::create_dir(&path) {
                Ok(()) => return Self(path),
                Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => continue,
                Err(e) => panic!("{e}"),
            }
        }
    }
}
impl Drop for Temp {
    fn drop(&mut self) {
        fs::remove_dir_all(&self.0).expect("clean synthetic run root");
    }
}

pub fn named(major: u16, usn: i64, name: &[u16]) -> Vec<u8> {
    // USN_RECORD_V2 and V3 share a suffix after their differently sized reference pair.
    let mut b = vec![0; 4];
    b.extend(major.to_le_bytes());
    b.extend(0u16.to_le_bytes());
    if major == 2 {
        b.extend(0xabcd_0001_0203_0405u64.to_le_bytes());
        b.extend(7u64.to_le_bytes());
    } else {
        b.extend(0x0123456789abcdef_a1b2c3d4e5f60718u128.to_le_bytes());
        b.extend(9u128.to_le_bytes());
    }
    b.extend(usn.to_le_bytes());
    b.extend(STAMP.to_le_bytes());
    b.extend(0xc0000100u32.to_le_bytes());
    b.extend(0x80000003u32.to_le_bytes());
    b.extend(0xfedc1234u32.to_le_bytes());
    b.extend(0x80000021u32.to_le_bytes());
    b.extend(((name.len() * 2) as u16).to_le_bytes());
    let offset = b.len() + 2 + 4;
    b.extend((offset as u16).to_le_bytes());
    b.resize(offset, 0xa5);
    for c in name {
        b.extend(c.to_le_bytes());
    }
    b.resize(b.len().next_multiple_of(8), 0xcc);
    let size = b.len() as u32;
    b[..4].copy_from_slice(&size.to_le_bytes());
    b
}
pub fn v4(usn: i64) -> Vec<u8> {
    let mut b = 96u32.to_le_bytes().to_vec();
    b.extend(4u16.to_le_bytes());
    b.extend(0u16.to_le_bytes());
    b.extend(0x0123456789abcdef_a1b2c3d4e5f60718u128.to_le_bytes());
    b.extend(9u128.to_le_bytes());
    b.extend(usn.to_le_bytes());
    b.extend(0x80000100u32.to_le_bytes());
    b.extend(0u32.to_le_bytes());
    b.extend(3u32.to_le_bytes());
    b.extend(2u16.to_le_bytes());
    b.extend(16u16.to_le_bytes());
    for n in [65536i64, 131072, 9007199254806528, 65536] {
        b.extend(n.to_le_bytes());
    }
    b
}
pub fn synthetic(usn: i64) -> Vec<u8> {
    named(2, usn, &"synthetic-file".encode_utf16().collect::<Vec<_>>())
}

type ReadHook = Box<dyn FnOnce(&mut Journal, i64)>;

pub struct Journal {
    pub id: u64,
    pub first: i64,
    pub next: i64,
    pub query_version: u8,
    pub entries: BTreeMap<i64, Vec<u8>>,
    pub batch: usize,
    pub query_error: Option<u32>,
    pub read_error: Option<(i64, u32)>,
    pub reads: Vec<i64>,
    pub queries: usize,
    pub on_read: Option<ReadHook>,
    manifest: Option<PathBuf>,
}
impl Journal {
    pub fn new(first: i64, next: i64, usns: &[i64]) -> Self {
        Self {
            id: ID,
            first,
            next,
            query_version: 2,
            entries: usns.iter().map(|&u| (u, synthetic(u))).collect(),
            batch: usize::MAX,
            query_error: None,
            read_error: None,
            reads: vec![],
            queries: 0,
            on_read: None,
            manifest: None,
        }
    }
    fn still_collecting(&self) {
        assert!(
            !self.manifest.as_ref().is_some_and(|p| p.exists()),
            "manifest appeared while source still in use"
        );
    }
}
impl Source for Journal {
    fn query(&mut self) -> Result<Vec<u8>, u32> {
        self.still_collecting();
        self.queries += 1;
        if let Some(code) = self.query_error {
            return Err(code);
        }
        let mut b = self.id.to_le_bytes().to_vec();
        for n in [self.first, self.next, 0, i64::MAX, 1 << 40, 1 << 20] {
            b.extend(n.to_le_bytes());
        }
        if self.query_version >= 1 {
            b.extend(2u16.to_le_bytes());
            b.extend(4u16.to_le_bytes());
        }
        if self.query_version == 1 {
            b.resize(64, 0); // Tail padding in USN_JOURNAL_DATA_V1.
        }
        if self.query_version == 2 {
            b.extend(1u32.to_le_bytes());
            b.extend(65536u64.to_le_bytes());
            b.extend(9007199254740993i64.to_le_bytes());
        }
        Ok(b)
    }
    fn read(&mut self, id: u64, start: i64, out: &mut [u8]) -> Result<usize, u32> {
        self.still_collecting();
        assert_eq!(id, self.id);
        assert!(self.reads.len() < 64, "collector did not terminate");
        self.reads.push(start);
        if let Some(update) = self.on_read.take() {
            update(self, start);
        }
        if let Some((at, code)) = self.read_error {
            if at == start {
                return Err(code);
            }
        }
        if start != 0 && start < self.first {
            return Err(1181);
        }
        let mut pos = 8;
        let mut next = self.next;
        for (index, (&usn, bytes)) in self
            .entries
            .range(start.max(self.first)..self.next)
            .enumerate()
        {
            if index == self.batch || pos + bytes.len() > out.len() {
                assert!(pos > 8);
                next = usn;
                break;
            }
            out[pos..pos + bytes.len()].copy_from_slice(bytes);
            pos += bytes.len();
        }
        out[..8].copy_from_slice(&next.to_le_bytes());
        Ok(pos)
    }
    fn message(&self, c: u32) -> String {
        format!("synthetic system message {c}")
    }
}
pub fn run_id(t: u32) -> String {
    format!("19700101T0000{t:02}Z")
}
pub fn start_time(t: u32) -> String {
    format!("1970-01-01T00:00:{t:02}.1234567Z")
}
pub fn identity() -> Identity {
    Identity {
        volume_path: r"\\.\S:".into(),
        volume_guid_path: Some(r"\\?\Volume{00000000-0000-0000-0000-000000000001}\".into()),
        volume_serial: 0x0001abcdef012345,
    }
}
pub fn options(root: &Path) -> Options {
    Options {
        root: root.to_owned(),
        buffer_bytes: 65536,
        collector_version: VERSION.into(),
    }
}
pub fn field<'a>(v: &'a Value, k: &str) -> &'a Value {
    v.get(k).unwrap_or_else(|| panic!("missing {k} in {v}"))
}
pub fn check(v: &Value, wanted: Value) {
    for (k, x) in wanted.as_object().unwrap() {
        assert_eq!(field(v, k), x, "field {k}");
    }
}
pub fn raw(v: &Value) -> Vec<u8> {
    STANDARD
        .decode(field(v, "raw_b64").as_str().unwrap())
        .unwrap()
}
pub struct Run {
    pub dir: PathBuf,
    pub rows: Vec<Value>,
    pub manifest: Value,
    pub code: i32,
}
impl Run {
    pub fn kinds(&self) -> Vec<&str> {
        self.rows
            .iter()
            .map(|v| v["kind"].as_str().unwrap())
            .collect()
    }
    pub fn records(&self) -> Vec<&Value> {
        self.rows
            .iter()
            .filter(|v| v["kind"] == "usn_record")
            .collect()
    }
    pub fn usns(&self) -> Vec<i64> {
        self.records()
            .iter()
            .map(|v| v["usn"].as_str().unwrap().parse().unwrap())
            .collect()
    }
    pub fn windows(&self) -> Vec<&Value> {
        self.rows
            .iter()
            .filter(|v| v["kind"] == "forgotten_window")
            .collect()
    }
    pub fn start(&self) -> &Value {
        self.rows.first().unwrap()
    }
    pub fn end(&self) -> &Value {
        self.rows.last().unwrap()
    }
}
pub fn run(root: &Temp, j: &mut Journal, t: u32) -> Run {
    let rid = run_id(t);
    let dir = root.0.join(KEY).join(&rid);
    j.manifest = Some(dir.join("manifest.json"));
    j.reads.clear();
    let now = EPOCH + i64::from(t) * 10000000 + 1234567;
    let result = collect::run(j, &identity(), &options(&root.0), &mut || now).unwrap();
    assert_eq!(result.run_dir, dir);
    let bytes = fs::read(dir.join("records.jsonl")).unwrap();
    assert!(bytes.ends_with(b"\n"));
    assert!(!bytes.contains(&b'\r'));
    let rows: Vec<Value> = std::str::from_utf8(&bytes)
        .unwrap()
        .split_terminator('\n')
        .map(|s| serde_json::from_str(s).unwrap())
        .collect();
    let manifest: Value =
        serde_json::from_slice(&fs::read(dir.join("manifest.json")).unwrap()).unwrap();
    check(
        &manifest,
        json!({"schema":"yanantin.usn.manifest/1","run_id":rid,"volume_key":KEY,"collector_version":VERSION,"started_utc":start_time(t),"finished_utc":start_time(t)}),
    );
    check(
        &manifest["records"],
        json!({"path":"records.jsonl","lines":rows.len(),"bytes":bytes.len(),"sha256":Sha256::digest(&bytes).iter().map(|b|format!("{b:02x}")).collect::<String>()}),
    );
    let mut counts = BTreeMap::new();
    let mut versions = BTreeMap::new();
    for (seq, v) in rows.iter().enumerate() {
        check(
            v,
            json!({"schema":"yanantin.usn/1","seq":seq,"run_id":rid,"volume_key":KEY}),
        );
        *counts
            .entry(v["kind"].as_str().unwrap().to_owned())
            .or_insert(0usize) += 1;
        if v["kind"] == "usn_record" {
            *versions
                .entry(v["major_version"].to_string())
                .or_insert(0usize) += 1;
        }
    }
    let mut expected_counts = json!(counts);
    expected_counts["usn_record_by_major_version"] = json!(versions);
    assert_eq!(manifest["counts"], expected_counts);
    let r = Run {
        dir,
        rows,
        manifest,
        code: result.exit_code,
    };
    assert_eq!(r.start()["kind"], "run_start");
    assert_eq!(r.end()["kind"], "run_end");
    assert_eq!(counts["run_start"], 1);
    assert_eq!(counts["run_end"], 1);
    check(
        r.start(),
        json!({"volume_serial":"0001abcdef012345","volume_path":identity().volume_path,"volume_guid_path":identity().volume_guid_path,"collector_version":VERSION}),
    );
    for key in ["outcome", "next_usn", "last_record_timestamp_utc"] {
        assert_eq!(field(&r.manifest, key), field(r.end(), key));
    }
    assert_eq!(
        field(&r.manifest, "start_usn"),
        field(r.start(), "start_usn")
    );
    let journal = field(r.start(), "journal");
    assert_eq!(field(&r.manifest, "journal_id"), &journal["usn_journal_id"]);
    r
}
