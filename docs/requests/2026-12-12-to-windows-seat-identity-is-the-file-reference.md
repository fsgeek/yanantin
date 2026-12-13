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
