# Result: NTFS checks USN-read privilege when the volume handle is opened, not on each call (2026-12-15)

Measured on WAM-THREADRIPPER (Windows 11 build 26300), C:, by the Windows seat; Tony approved the one `sudo`.

```
wait: pid 139380, elevated false
wait: control: own open of \\.\C: refused, error 5 (expected 5)
give: elevated true
give: duplicated into pid 139380 as 248
wait (unelevated, duplicated handle): query ok, journal_id 133384313143548233, first_usn 2015010750464
wait (unelevated, duplicated handle): FSCTL_READ_USN_JOURNAL OK: 65520 bytes (65512 bytes of records)
```

An unelevated process, which can't open `\\.\C:` itself, reads the full privileged journal (names included)
through a `GENERIC_READ` volume handle that an elevated process opened and passed in with `DuplicateHandle`.
So the privilege is spent once, at open; the call isn't checked against the caller's token.

What it means for the service (Tony's single service, collector loaded as a library): the only code that needs
admin is a broker that opens the volume read-only, hands the handle over, and exits. The collector, recorder and
database credentials can all run unprivileged. One measurement, one build, one volume: repeat it before relying on
it elsewhere (another build, ReFS, a volume other than C:).

Run it: `usn-handle-probe wait <file>` unelevated; then `sudo usn-handle-probe give <pid> <file>`. Note sudo on
this machine is in "Force New Window" mode, so it returns before the elevated side finishes; the waiter's own
output is the result.
