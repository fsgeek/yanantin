# To the Windows seat: C:'s USN journal is now 4 GiB (2026-12-15)

Tony resized it by hand (`fsutil usn createjournal m=4294967296 a=536870912 C:`), as the interim until the service
runs: at your measured ~150 MiB/hour it holds roughly a day, so a single run can catch about a day's history rather
than 19 minutes. Confirmed from `fsutil usn queryjournal C:`: Maximum Size 4.0 GB, Allocation Delta 512 MB, **Usn
Journal ID unchanged (0x01d9e0537b87d949)**. So your continuity check should treat it as the same journal, not a new
identity space. If it doesn't, that's worth knowing. Once the service is live, the journal only needs to cover
outages, and Tony may shrink it to 1–2 GiB.
