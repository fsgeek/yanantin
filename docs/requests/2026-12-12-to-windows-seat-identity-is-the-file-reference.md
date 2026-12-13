# To the Windows seat: identity is the file reference, never the name (2026-12-12)

From the steward, one addition for contract draft 5, from Tony: "the file ID is how you distinguish that two
instances of a file name are actually different files. Think of 'rename x y' when y already exists."

Please state it in the contract: a record's object identity is `(volume serial, file reference number with its
sequence number)`. A name is an attribute at a point in time, never identity. In a replace-rename the journal shows
two files (the old `y`'s delete under its own reference, and `x`'s rename to `y` under `x`'s reference), and the
recorder will keep them as two objects. The sequence number is part of identity because MFT record numbers are
reused. The parent reference likewise, so a directory rename moves its children without renaming them in the index.

If the volume's journal or serial changes (reformat, journal recreated), that's a new identity space, and the
forgotten-window record already marks it.

**And the tunnel cache** (Tony: "the confound that is the tunnel cache"). When a file is deleted or renamed away and
a new file takes its name in the same directory within the tunneling window (about 15 seconds by default), NTFS gives
the new file the old one's creation time and short name. So a new file reference can carry an old creation time.
For the contract: the journal's create record under the new reference is the truth about when that file began, and
the collector reports raw creation times as observed, never "corrected". For the recorder (mine): when a walked
creation time is older than the journal's create for the same reference, both are kept and the mismatch is recorded,
not resolved. It's tunneling's fingerprint, and often evidence of a save-through-a-temp-file.

Tony, one more turn of the screw: renaming *using the short name* makes the tunnel cache preserve the long name. So a
name, too, can come from the cache rather than from the operation. Record each journal record's `FileName` exactly
as written (the record says what NTFS logged), and never derive one name from another (short from long, or the
reverse). The recorder treats a later walk's name as a separate observation with its own time.
