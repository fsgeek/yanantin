mod support;
use serde_json::{Value, json};
use std::{collections::BTreeSet, fs};
use support::*;
use yanantin_usn::collect;

fn flags(v: &Value, key: &str, value: u32, unknown: u32, names: &[&str]) {
    assert_eq!(v[key], value);
    assert_eq!(v[format!("{key}_unknown_bits")], unknown);
    assert_eq!(v[format!("{key}_flags")], json!(names));
}
fn journal_header(first: i64, next: i64, v0: bool) -> Value {
    let mut j = json!({"usn_journal_id":ID.to_string(),"first_usn":first.to_string(),"next_usn":next.to_string(),"lowest_valid_usn":"0","max_usn":i64::MAX.to_string(),"maximum_size":"1099511627776","allocation_delta":"1048576","min_supported_major_version":2,"max_supported_major_version":4,"flags":1,"range_track_chunk_size":"65536","range_track_file_size_threshold":"9007199254740993"});
    if v0 {
        for k in [
            "min_supported_major_version",
            "max_supported_major_version",
            "flags",
            "range_track_chunk_size",
            "range_track_file_size_threshold",
        ] {
            j[k] = Value::Null;
        }
    }
    j
}
fn window(
    run: &Run,
    reason: &str,
    from: Option<i64>,
    to: Option<i64>,
    after: Option<&str>,
    t: u32,
) -> Value {
    let windows = run.windows();
    assert_eq!(windows.len(), 1);
    let w = windows[0];
    check(
        w,
        json!({"reason":reason,"from_usn":from.map(|u|u.to_string()),"to_usn":to.map(|u|u.to_string()),"bounded_after":after,"bounded_before":start_time(t)}),
    );
    assert!(field(w, "detail").is_string());
    w.clone()
}
fn resume(r: &Run, t: u32, next: i64) {
    assert_eq!(
        r.start()["resume_from"],
        json!({"run_id":run_id(t),"journal_id":ID.to_string(),"next_usn":next.to_string()})
    );
}
#[test]
fn synthetic_known_records_preserve_fields_bytes_and_order() {
    let root = Temp::new();
    let u = 9007199254740992;
    let mut j = Journal::new(u, u + 4096, &[]);
    let name: Vec<_> = "synthetic-🦀".encode_utf16().collect();
    let mut broken: Vec<_> = "synthetic-".encode_utf16().collect();
    broken.extend([0xd800, 0x78]);
    j.entries.insert(u, named(2, u, &name));
    j.entries.insert(u + 1024, v4(u + 1024));
    j.entries.insert(u + 2048, named(3, u + 2048, &broken));
    let r = run(&root, &mut j, 1);
    assert_eq!(r.code, 0);
    assert_eq!(
        r.kinds(),
        [
            "run_start",
            "forgotten_window",
            "usn_record",
            "usn_record",
            "usn_record",
            "run_end"
        ]
    );
    check(
        r.start(),
        json!({"resume_from":null,"skipped_runs":[],"start_usn":u.to_string()}),
    );
    window(&r, "before_first_run", None, Some(u), None, 1);
    check(&r.start()["journal"], journal_header(u, u + 4096, false));
    check(&r.end()["journal"], journal_header(u, u + 4096, false));
    check(
        r.end(),
        json!({"outcome":"complete","next_usn":(u+4096).to_string(),"last_record_timestamp_utc":RECORD_TIME}),
    );
    for ((&usn, b), v) in j.entries.iter().zip(r.records()) {
        let major = b[4];
        check(
            v,
            json!({"usn":usn.to_string(),"major_version":major,"minor_version":0,"record_length":b.len()}),
        );
        assert_eq!(raw(v), *b);
        let (reference, parent) = if major == 2 {
            ("0xabcd000102030405", "0x0000000000000007")
        } else {
            (
                "0x0123456789abcdefa1b2c3d4e5f60718",
                "0x00000000000000000000000000000009",
            )
        };
        check(
            v,
            json!({"file_reference_number":reference,"parent_file_reference_number":parent}),
        );
        if major == 4 {
            flags(v, "reason", 0x80000100, 0, &["FILE_CREATE", "CLOSE"]);
            flags(v, "source_info", 0, 0, &[]);
            check(
                v,
                json!({"remaining_extents":3,"number_of_extents":2,"extent_size":16,"extents":[{"offset":"65536","length":"131072"},{"offset":"9007199254806528","length":"65536"}]}),
            );
            for k in ["timestamp", "timestamp_utc", "file_name", "file_attributes"] {
                assert!(v.get(k).is_none());
            }
        } else {
            flags(
                v,
                "reason",
                0xc0000100,
                0x40000000,
                &["FILE_CREATE", "CLOSE"],
            );
            flags(
                v,
                "source_info",
                0x80000003,
                0x80000000,
                &["DATA_MANAGEMENT", "AUXILIARY_DATA"],
            );
            flags(
                v,
                "file_attributes",
                0x80000021,
                0x80000000,
                &["READONLY", "ARCHIVE"],
            );
            check(
                v,
                json!({"timestamp":STAMP.to_string(),"timestamp_utc":RECORD_TIME,"security_id":0xfedc1234u32}),
            );
            if major == 2 {
                check(
                    v,
                    json!({"mft_index":0x000102030405u64.to_string(),"mft_sequence":0xabcd,"file_name_length":name.len()*2,"file_name_offset":64,"file_name":"synthetic-🦀","file_name_lossy":false}),
                );
            } else {
                check(
                    v,
                    json!({"file_name_length":broken.len()*2,"file_name_offset":80,"file_name":"synthetic-�x","file_name_lossy":true}),
                );
            }
        }
    }
}
#[test]
fn synthetic_future_version_keeps_only_header_and_raw() {
    let root = Temp::new();
    let mut j = Journal::new(16, 512, &[]);
    let b = vec![16, 0, 0, 0, 99, 0, 13, 0, 1, 2, 3, 4, 5, 6, 7, 8];
    j.entries.insert(16, b.clone());
    let r = run(&root, &mut j, 2);
    assert_eq!(r.code, 0);
    assert_eq!(
        r.kinds(),
        ["run_start", "forgotten_window", "usn_record", "run_end"]
    );
    let v = r.records()[0];
    check(
        v,
        json!({"major_version":99,"minor_version":13,"record_length":16,"undecoded":true}),
    );
    assert_eq!(raw(v), b);
    assert_eq!(
        v.as_object().unwrap().len(),
        10,
        "five envelope and five unknown-version fields"
    );
}
#[test]
fn synthetic_v0_empty_run_and_ordinary_noncontiguous_resume() {
    let root = Temp::new();
    let mut j = Journal::new(0, 0, &[]);
    j.query_version = 0;
    let a = run(&root, &mut j, 1);
    assert_eq!(a.code, 0);
    check(&a.start()["journal"], journal_header(0, 0, true));
    check(&a.end()["journal"], journal_header(0, 0, true));
    assert_eq!(a.kinds(), ["run_start", "forgotten_window", "run_end"]);
    check(
        a.end(),
        json!({"outcome":"complete","next_usn":"0","last_record_timestamp_utc":null}),
    );
    j.next = 2048;
    j.entries.insert(0, synthetic(0));
    j.entries.insert(1024, synthetic(1024));
    let b = run(&root, &mut j, 2);
    resume(&b, 1, 0);
    assert_eq!(b.usns(), [0, 1024]);
    assert!(b.windows().is_empty());
    assert_eq!(b.code, 0);
    j.next = 8192;
    j.entries.insert(4096, synthetic(4096));
    let c = run(&root, &mut j, 3);
    resume(&c, 2, 2048);
    assert_eq!(c.start()["start_usn"], "2048");
    assert_eq!(c.usns(), [4096]);
    assert!(c.windows().is_empty());
    assert_eq!(c.code, 0);
    assert_eq!(c.end()["next_usn"], "8192");
}
#[test]
fn synthetic_planned_discontinuities_restart_at_first_available() {
    for reason in ["wrapped", "journal_recreated", "resume_beyond_journal"] {
        let root = Temp::new();
        let mut j = Journal::new(512, 1024, &[512]);
        let a = run(&root, &mut j, 1);
        assert_eq!(a.code, 0);
        let first = match reason {
            "wrapped" => 2048,
            "journal_recreated" => a.usns()[0],
            _ => 64,
        };
        j = Journal::new(
            first,
            if reason == "resume_beyond_journal" {
                256
            } else {
                4096
            },
            &[first],
        );
        if reason == "journal_recreated" {
            j.id = ID - 1;
        }
        let b = run(&root, &mut j, 2);
        assert_eq!(b.code, 0);
        resume(&b, 1, 1024);
        assert_eq!(
            b.kinds(),
            ["run_start", "forgotten_window", "usn_record", "run_end"]
        );
        let w = window(&b, reason, Some(1024), Some(first), Some(RECORD_TIME), 2);
        check(
            &w,
            json!({"old_journal_id":ID.to_string(),"new_journal_id":j.id.to_string()}),
        );
        assert_eq!(b.start()["start_usn"], first.to_string());
        assert_eq!(j.reads[0], first);
        assert_eq!(b.usns(), [first]);
        assert_eq!(b.end()["next_usn"], j.next.to_string());
    }
}
#[test]
fn synthetic_wrap_after_one_batch_records_loss_at_failed_nonzero_cursor() {
    let root = Temp::new();
    let mut j = Journal::new(0, 256, &[0]);
    run(&root, &mut j, 1);
    j.next = 2048;
    j.batch = 1;
    for u in [256, 512, 1536] {
        j.entries.insert(u, synthetic(u));
    }
    j.on_read = Some(Box::new(|j, _| {
        j.on_read = Some(Box::new(|j, _| j.first = 1536))
    }));
    let b = run(&root, &mut j, 2);
    assert_eq!(b.code, 0);
    assert_eq!(j.reads, [256, 512, 1536]);
    assert_eq!(
        b.kinds(),
        [
            "run_start",
            "usn_record",
            "forgotten_window",
            "usn_record",
            "run_end"
        ]
    );
    check(
        b.windows()[0],
        json!({"reason":"wrapped","from_usn":"512","to_usn":"1536","old_journal_id":ID.to_string(),"new_journal_id":ID.to_string(),"bounded_before":start_time(2)}),
    );
    assert_eq!(b.usns(), [256, 1536]);
    assert_eq!(b.end()["journal"]["first_usn"], "1536");
}
fn zero_purge(empty: bool) {
    let root = Temp::new();
    let mut j = Journal::new(0, 0, &[]);
    run(&root, &mut j, 1);
    j.next = 2048;
    for u in [0, 1024] {
        j.entries.insert(u, synthetic(u));
    }
    let landing = if empty { 2048 } else { 1024 };
    j.on_read = Some(Box::new(move |j, _| j.first = landing));
    let b = run(&root, &mut j, 2);
    resume(&b, 1, 0);
    assert_eq!(b.code, 0);
    window(
        &b,
        "wrapped",
        Some(0),
        Some(landing),
        Some(&start_time(1)),
        2,
    );
    assert_eq!(b.start()["start_usn"], "0");
    assert_eq!(j.reads, [0]);
    let expected = if empty { vec![] } else { vec![1024] };
    assert_eq!(b.usns(), expected);
    assert_eq!(b.rows[1]["kind"], "forgotten_window");
}
#[test]
fn synthetic_successful_zero_read_after_purge() {
    zero_purge(false);
}
#[test]
fn synthetic_header_only_zero_read_after_purge() {
    zero_purge(true);
}

#[test]
fn synthetic_unverifiable_zero_read_jump_records_query_failure() {
    let root = Temp::new();
    let mut j = Journal::new(0, 0, &[]);
    run(&root, &mut j, 1);
    j.next = 2048;
    j.entries.insert(0, synthetic(0));
    j.entries.insert(1024, synthetic(1024));
    j.on_read = Some(Box::new(|j, _| {
        j.first = 1024;
        j.query_error = Some(5);
    }));
    let b = run(&root, &mut j, 2);
    assert_ne!(b.code, 0);
    assert_eq!(b.end()["outcome"], "error");
    assert!(b.rows.iter().any(|v| v["kind"] == "read_error"
        && v["stage"] == "query"
        && v["win32_error"] == 5
        && v["message"] == "synthetic system message 5"));
}
#[test]
fn synthetic_absent_and_denied_query_errors() {
    for (code, exit) in [(1178, 3), (1179, 3), (5, 4)] {
        let root = Temp::new();
        let mut j = Journal::new(0, 0, &[]);
        j.query_error = Some(code);
        let r = run(&root, &mut j, 1);
        assert_eq!(r.code, exit);
        assert!(j.reads.is_empty());
        check(
            r.start(),
            json!({"journal":null,"start_usn":null,"resume_from":null}),
        );
        check(
            r.end(),
            json!({"outcome":"error","journal":null,"next_usn":null,"last_record_timestamp_utc":null}),
        );
        if exit == 3 {
            assert_eq!(
                r.kinds(),
                ["run_start", "forgotten_window", "read_error", "run_end"]
            );
            window(&r, "journal_absent", None, None, None, 1);
        } else {
            assert_eq!(r.kinds(), ["run_start", "read_error", "run_end"]);
        }
        check(
            &r.rows[r.rows.len() - 2],
            json!({"stage":"query","win32_error":code,"message":format!("synthetic system message {code}"),"offset":null,"at_usn":null}),
        );
    }
}
#[test]
fn synthetic_partial_read_error_is_skipped_and_records_are_retried() {
    let root = Temp::new();
    let mut j = Journal::new(0, 512, &[0]);
    run(&root, &mut j, 1);
    j.next = 2048;
    j.entries.insert(512, synthetic(512));
    j.entries.insert(1024, synthetic(1024));
    j.batch = 1;
    j.read_error = Some((1024, 23));
    let b = run(&root, &mut j, 2);
    assert_eq!(b.code, 6);
    assert_eq!(
        b.kinds(),
        ["run_start", "usn_record", "read_error", "run_end"]
    );
    assert_eq!(b.end()["outcome"], "error");
    check(
        &b.rows[2],
        json!({"stage":"read","win32_error":23,"message":"synthetic system message 23","offset":null,"at_usn":"1024"}),
    );
    j.read_error = None;
    let c = run(&root, &mut j, 3);
    resume(&c, 1, 512);
    assert_eq!(c.usns(), [512, 1024]);
    assert!(c.windows().is_empty());
    assert_eq!(c.code, 0);
    assert_eq!(c.start()["skipped_runs"][0]["run_id"], run_id(2));
}
#[test]
fn synthetic_parse_error_keeps_full_tail_and_continues_next_batch() {
    let root = Temp::new();
    let mut j = Journal::new(128, 4096, &[128, 1024, 2048]);
    j.batch = 2;
    let bad = vec![128, 0, 0, 0, 2, 0, 0, 0, 0xca, 0xfe, 0xba, 0xbe];
    j.entries.insert(1024, bad.clone());
    let r = run(&root, &mut j, 1);
    assert_eq!(r.code, 2);
    assert_eq!(
        r.kinds(),
        [
            "run_start",
            "forgotten_window",
            "usn_record",
            "read_error",
            "usn_record",
            "run_end"
        ]
    );
    assert_eq!(j.reads, [128, 2048]);
    assert_eq!(r.usns(), [128, 2048]);
    assert_eq!(r.end()["next_usn"], "4096");
    check(
        &r.rows[3],
        json!({"stage":"parse","offset":8+j.entries[&128].len(),"win32_error":null}),
    );
    assert!(!r.rows[3]["message"].as_str().unwrap().is_empty());
    assert_eq!(raw(&r.rows[3]), bad);
    check(r.end(), json!({"outcome":"complete"}));
    let next = run(&root, &mut j, 2);
    resume(&next, 1, 4096);
    assert!(next.windows().is_empty());
}
#[test]
fn synthetic_read_straddling_initial_end_defers_new_records() {
    let root = Temp::new();
    let mut j = Journal::new(256, 1024, &[256]);
    j.on_read = Some(Box::new(|j, _| {
        j.entries.insert(1024, synthetic(1024));
        j.entries.insert(2048, synthetic(2048));
        j.next = 4096;
    }));
    let a = run(&root, &mut j, 1);
    assert_eq!(a.usns(), [256]);
    assert_eq!(a.end()["next_usn"], "1024");
    assert_eq!(a.end()["journal"]["next_usn"], "4096");
    let b = run(&root, &mut j, 2);
    resume(&b, 1, 1024);
    assert_eq!(b.usns(), [1024, 2048]);
    assert!(b.windows().is_empty());
}
#[test]
fn synthetic_reads_end_at_initial_boundary_even_as_journal_grows() {
    let root = Temp::new();
    let mut j = Journal::new(256, 1024, &[256]);
    j.batch = 1;
    j.on_read = Some(Box::new(|j, _| {
        j.entries.insert(1024, synthetic(1024));
        j.next = 2048;
    }));
    let a = run(&root, &mut j, 1);
    assert_eq!(a.usns(), [256]);
    assert_eq!(j.reads, [256]);
    check(&a.end()["journal"], journal_header(256, 2048, false));
    let b = run(&root, &mut j, 2);
    assert_eq!(b.usns(), [1024]);
    resume(&b, 1, 1024);
}

#[test]
fn synthetic_malformed_tail_after_bound_waits_for_next_run() {
    let root = Temp::new();
    let mut j = Journal::new(256, 1024, &[256]);
    let tail = vec![24, 0, 0, 0, 2, 0, 0, 0];
    let appended = tail.clone();
    j.on_read = Some(Box::new(move |j, _| {
        j.entries.insert(1024, synthetic(1024));
        j.entries.insert(2048, appended);
        j.next = 4096;
    }));
    let a = run(&root, &mut j, 1);
    assert_eq!(a.code, 0);
    assert_eq!(
        a.kinds(),
        ["run_start", "forgotten_window", "usn_record", "run_end"]
    );
    assert_eq!(a.usns(), [256]);
    check(a.end(), json!({"next_usn":"1024","outcome":"complete"}));
    let b = run(&root, &mut j, 2);
    resume(&b, 1, 1024);
    assert_eq!(b.code, 2);
    assert_eq!(
        b.kinds(),
        ["run_start", "usn_record", "read_error", "run_end"]
    );
    assert_eq!(b.usns(), [1024]);
    assert_eq!(b.rows[2]["stage"], "parse");
    assert_eq!(raw(&b.rows[2]), tail);
}

#[test]
fn synthetic_v1_query_has_versions_and_null_range_fields() {
    let root = Temp::new();
    let mut j = Journal::new(0, 0, &[]);
    j.query_version = 1;
    let r = run(&root, &mut j, 1);
    let mut expected = journal_header(0, 0, true);
    expected["min_supported_major_version"] = json!(2);
    expected["max_supported_major_version"] = json!(4);
    check(&r.start()["journal"], expected.clone());
    check(&r.end()["journal"], expected);
}

#[test]
fn synthetic_unknown_journal_ids_are_present_as_null() {
    let root = Temp::new();
    let mut j = Journal::new(0, 0, &[]);
    j.query_error = Some(1179);
    let absent = run(&root, &mut j, 1);
    check(
        absent.windows()[0],
        json!({"old_journal_id":null,"new_journal_id":null}),
    );
    j.query_error = None;
    let first = run(&root, &mut j, 2);
    check(
        first.windows()[0],
        json!({"old_journal_id":null,"new_journal_id":ID.to_string()}),
    );
}

#[test]
fn synthetic_nonparse_error_has_null_raw_bytes() {
    let root = Temp::new();
    let mut j = Journal::new(0, 0, &[]);
    j.query_error = Some(5);
    let r = run(&root, &mut j, 1);
    check(
        &r.rows[1],
        json!({"kind":"read_error","stage":"query","raw_b64":null}),
    );
}

#[test]
fn synthetic_closing_query_preserves_parse_exit() {
    let root = Temp::new();
    let mut j = Journal::new(128, 1024, &[128]);
    j.entries.insert(512, vec![24, 0, 0, 0, 2, 0, 0, 0]);
    j.on_read = Some(Box::new(|j, _| j.query_error = Some(5)));
    let r = run(&root, &mut j, 1);
    assert_eq!(r.code, 2);
    assert_eq!(
        r.kinds(),
        [
            "run_start",
            "forgotten_window",
            "usn_record",
            "read_error",
            "read_error",
            "run_end"
        ]
    );
    assert_eq!(r.rows[3]["stage"], "parse");
    check(&r.rows[4], json!({"stage":"query","win32_error":5}));
    check(r.end(), json!({"journal":null,"outcome":"complete"}));
}
fn corrupt_candidate(defect: &str) {
    let root = Temp::new();
    let mut j = Journal::new(128, 512, &[128]);
    let a = run(&root, &mut j, 1);
    let files = ["manifest.json", "records.jsonl"];
    let original = files.map(|f| fs::read(a.dir.join(f)).unwrap());
    j.next = 1024;
    j.entries.insert(512, synthetic(512));
    let b = run(&root, &mut j, 2);
    let path = b.dir.join("manifest.json");
    let mut m = b.manifest;
    match defect {
        "missing" => fs::remove_file(path).unwrap(),
        "malformed" => fs::write(path, b"{synthetic").unwrap(),
        key => {
            m["records"][key] = if key == "sha256" {
                json!("0".repeat(64))
            } else {
                json!(m["records"][key].as_u64().unwrap() + 1)
            };
            fs::write(path, serde_json::to_vec(&m).unwrap()).unwrap();
        }
    }
    let c = run(&root, &mut j, 3);
    resume(&c, 1, 512);
    assert_eq!(c.usns(), [512]);
    let skipped = c.start()["skipped_runs"].as_array().unwrap();
    assert_eq!(skipped.len(), 1);
    assert_eq!(skipped[0]["run_id"], run_id(2));
    assert!(!skipped[0]["why"].as_str().unwrap().is_empty());
    assert_eq!(files.map(|f| fs::read(a.dir.join(f)).unwrap()), original);
}
#[test]
fn synthetic_skip_missing_manifest() {
    corrupt_candidate("missing");
}
#[test]
fn synthetic_skip_unparseable_manifest() {
    corrupt_candidate("malformed");
}
#[test]
fn synthetic_skip_wrong_digest() {
    corrupt_candidate("sha256");
}
#[test]
fn synthetic_skip_wrong_line_count() {
    corrupt_candidate("lines");
}
#[test]
fn synthetic_skip_wrong_byte_count() {
    corrupt_candidate("bytes");
}

#[test]
fn synthetic_missing_records_file_invalidates_manifest() {
    let root = Temp::new();
    let mut j = Journal::new(128, 512, &[128]);
    run(&root, &mut j, 1);
    j.entries.insert(512, synthetic(512));
    j.next = 1024;
    let b = run(&root, &mut j, 2);
    fs::remove_file(b.dir.join("records.jsonl")).unwrap();
    let c = run(&root, &mut j, 3);
    resume(&c, 1, 512);
    assert_eq!(c.usns(), [512]);
    let skipped = c.start()["skipped_runs"].as_array().unwrap();
    assert_eq!(skipped.len(), 1);
    assert_eq!(skipped[0]["run_id"], run_id(2));
    assert!(!skipped[0]["why"].as_str().unwrap().is_empty());
}

#[test]
fn synthetic_manifest_uses_finish_clock_after_read() {
    use std::{cell::Cell, rc::Rc};
    let root = Temp::new();
    let mut j = Journal::new(128, 512, &[128]);
    let ticks = Rc::new(Cell::new(EPOCH + 11234567));
    let clock = ticks.clone();
    j.on_read = Some(Box::new(move |_, _| clock.set(EPOCH + 21234567)));
    let r = collect::run(&mut j, &identity(), &options(&root.0), &mut || ticks.get()).unwrap();
    assert_eq!(r.exit_code, 0);
    assert_eq!(r.run_dir, root.0.join(KEY).join(run_id(1)));
    let manifest: Value =
        serde_json::from_slice(&fs::read(r.run_dir.join("manifest.json")).unwrap()).unwrap();
    check(
        &manifest,
        json!({"started_utc":start_time(1),"finished_utc":start_time(2)}),
    );
}

#[test]
fn synthetic_last_record_time_bounds_the_next_gap() {
    let root = Temp::new();
    let mut j = Journal::new(128, 1024, &[128, 512]);
    // Swap the second V2 timestamp for a different pre-run FILETIME.
    j.entries.get_mut(&512).unwrap()[32..40].copy_from_slice(&EPOCH.to_le_bytes());
    let a = run(&root, &mut j, 1);
    let last = "1970-01-01T00:00:00.0000000Z";
    assert_eq!(a.end()["last_record_timestamp_utc"], last);
    j.first = 2048;
    j.next = 4096;
    j.entries.insert(2048, synthetic(2048));
    let b = run(&root, &mut j, 2);
    window(&b, "wrapped", Some(1024), Some(2048), Some(last), 2);
}

#[test]
fn synthetic_drive_letter_reuse_does_not_cross_volume_serials() {
    let root = Temp::new();
    let mut j = Journal::new(128, 512, &[128]);
    run(&root, &mut j, 1);
    let mut other = identity();
    other.volume_serial = 0x0002abcdef012345;
    other.volume_guid_path = None;
    let mut other_journal = Journal::new(128, 512, &[128]);
    let b = collect::run(&mut other_journal, &other, &options(&root.0), &mut || {
        EPOCH + 21234567
    })
    .unwrap();
    assert_eq!(b.exit_code, 0);
    assert_eq!(
        b.run_dir,
        root.0.join("ntfs-0002abcdef012345").join(run_id(2))
    );
    let bytes = fs::read_to_string(b.run_dir.join("records.jsonl")).unwrap();
    let rows: Vec<Value> = bytes
        .lines()
        .map(|s| serde_json::from_str(s).unwrap())
        .collect();
    check(
        &rows[0],
        json!({"volume_serial":"0002abcdef012345","resume_from":null,"skipped_runs":[],"start_usn":"128"}),
    );
    check(&rows[0], json!({"volume_guid_path":null}));
    check(
        &rows[1],
        json!({"kind":"forgotten_window","reason":"before_first_run","from_usn":null,"to_usn":"128"}),
    );
}

#[test]
fn synthetic_interrupted_run_has_no_manifest_and_is_skipped() {
    let root = Temp::new();
    let mut j = Journal::new(0, 128, &[0]);
    run(&root, &mut j, 1);
    j.next = 1024;
    j.entries.insert(128, synthetic(128));
    j.entries.insert(512, synthetic(512));
    j.batch = 1;
    // Interrupt the second read after the collector processed the first batch.
    j.on_read = Some(Box::new(|j, _| {
        j.on_read = Some(Box::new(|_, _| {
            std::panic::panic_any("synthetic interruption")
        }))
    }));
    let interrupted =
        std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| run(&root, &mut j, 2)));
    let Err(payload) = interrupted else {
        panic!("expected synthetic interruption")
    };
    assert_eq!(
        payload.downcast_ref::<&str>(),
        Some(&"synthetic interruption")
    );
    let dir = root.0.join(KEY).join(run_id(2));
    assert!(dir.is_dir());
    assert!(!dir.join("manifest.json").exists());
    let c = run(&root, &mut j, 3);
    resume(&c, 1, 128);
    assert_eq!(c.usns(), [128, 512]);
    assert_eq!(c.start()["skipped_runs"][0]["run_id"], run_id(2));
}

#[test]
fn synthetic_failed_wrap_requery_reports_system_error() {
    let root = Temp::new();
    let mut j = Journal::new(128, 1024, &[128, 512]);
    j.on_read = Some(Box::new(|j, _| {
        j.first = 512;
        j.query_error = Some(5);
    }));
    let r = run(&root, &mut j, 1);
    assert_ne!(r.code, 0);
    assert_eq!(r.end()["outcome"], "error");
    assert!(
        r.rows.iter().any(|v| v["kind"] == "read_error"
            && v["stage"] == "query"
            && v["win32_error"] == 5
            && v["message"] == "synthetic system message 5"),
        "failed query must be recorded: {:?}",
        r.rows
    );
}

#[test]
fn synthetic_failed_final_query_is_recorded() {
    let root = Temp::new();
    let mut j = Journal::new(128, 512, &[128]);
    j.on_read = Some(Box::new(|j, _| j.query_error = Some(5)));
    let r = run(&root, &mut j, 1);
    assert_eq!(r.code, 0);
    assert_eq!(
        r.kinds(),
        [
            "run_start",
            "forgotten_window",
            "usn_record",
            "read_error",
            "run_end"
        ]
    );
    check(
        &r.rows[3],
        json!({"stage":"query","win32_error":5,"message":"synthetic system message 5","offset":null}),
    );
    check(
        r.end(),
        json!({"journal":null,"outcome":"complete","next_usn":"512"}),
    );
}

#[test]
fn synthetic_unwritable_run_root_reports_failure() {
    let root = Temp::new();
    let blocked = root.0.join("synthetic-regular-file");
    fs::write(&blocked, b"synthetic obstruction").unwrap();
    let mut j = Journal::new(0, 0, &[]);
    // The library can propagate an I/O error for its CLI caller to map to 5.
    if let Ok(result) = collect::run(&mut j, &identity(), &options(&blocked), &mut || EPOCH) {
        assert_eq!(result.exit_code, 5);
    }
    assert_eq!(fs::read(blocked).unwrap(), b"synthetic obstruction");
}

#[test]
fn synthetic_same_second_attempt_preserves_existing_files() {
    let root = Temp::new();
    let mut j = Journal::new(128, 512, &[128]);
    let a = run(&root, &mut j, 1);
    let paths = ["manifest.json", "records.jsonl"].map(|f| a.dir.join(f));
    let original = paths.each_ref().map(|p| fs::read(p).unwrap());
    let mut second = Journal::new(256, 1024, &[256]);
    let snapshot = || {
        paths
            .each_ref()
            .map(|p| fs::metadata(p).unwrap().modified().unwrap())
    };
    let modified = snapshot();
    let collision = collect::run(&mut second, &identity(), &options(&root.0), &mut || {
        EPOCH + 11234567
    });
    assert!(collision.is_err());
    assert_eq!(fs::read_dir(&a.dir).unwrap().count(), paths.len());
    assert_eq!(modified, snapshot());
    assert_eq!(original, paths.each_ref().map(|p| fs::read(p).unwrap()));
}

#[test]
fn synthetic_error_and_incomplete_directories_do_not_become_first_resume() {
    let root = Temp::new();
    let mut j = Journal::new(128, 512, &[128]);
    j.query_error = Some(5);
    run(&root, &mut j, 1);
    fs::create_dir(root.0.join(KEY).join(run_id(2))).unwrap();
    j.query_error = None;
    let r = run(&root, &mut j, 3);
    assert_eq!(r.code, 0);
    check(r.start(), json!({"resume_from":null,"start_usn":"128"}));
    window(&r, "before_first_run", None, Some(128), None, 3);
    let skipped = r.start()["skipped_runs"].as_array().unwrap();
    let ids: BTreeSet<_> = skipped
        .iter()
        .map(|s| {
            assert!(!field(s, "why").as_str().unwrap().is_empty());
            s["run_id"].as_str().unwrap().to_owned()
        })
        .collect();
    assert_eq!(skipped.len(), 2);
    assert_eq!(ids, BTreeSet::from([run_id(1), run_id(2)]));
}

#[test]
fn synthetic_layout_has_only_run_files_and_no_mutable_state() {
    fn listing(path: &std::path::Path) -> BTreeSet<String> {
        fs::read_dir(path)
            .unwrap()
            .map(|e| e.unwrap().file_name().into_string().unwrap())
            .collect()
    }
    let root = Temp::new();
    let mut j = Journal::new(0, 0, &[]);
    let a = run(&root, &mut j, 1);
    run(&root, &mut j, 2);
    assert_eq!(listing(&root.0), BTreeSet::from([KEY.into()]));
    assert_eq!(
        listing(&root.0.join(KEY)),
        BTreeSet::from([run_id(1), run_id(2)])
    );
    assert_eq!(
        listing(&a.dir),
        BTreeSet::from(["manifest.json".into(), "records.jsonl".into()])
    );
}
#[test]
fn synthetic_early_empty_read_stops_before_snapshot_end() {
    // A scripted header-only read exercises the explicit alternative termination condition.
    struct EmptyRead(Vec<i64>);
    impl collect::Source for EmptyRead {
        fn query(&mut self) -> Result<Vec<u8>, u32> {
            let mut b = Vec::new();
            for n in [ID, 128, 2048, 0, i64::MAX as u64, 1 << 20, 1 << 16] {
                b.extend(n.to_le_bytes());
            }
            Ok(b)
        }
        fn read(&mut self, _: u64, start: i64, out: &mut [u8]) -> Result<usize, u32> {
            self.0.push(start);
            assert_eq!(self.0.len(), 1);
            out[..8].copy_from_slice(&512i64.to_le_bytes());
            Ok(8)
        }
    }
    let root = Temp::new();
    let mut j = EmptyRead(vec![]);
    let r = collect::run(&mut j, &identity(), &options(&root.0), &mut || EPOCH).unwrap();
    assert_eq!(r.exit_code, 0);
    assert_eq!(j.0, [128]);
    let m: Value =
        serde_json::from_slice(&fs::read(r.run_dir.join("manifest.json")).unwrap()).unwrap();
    assert_eq!(m["next_usn"], "512");
}
