# To the Windows seat: Tier 0 approved, in your order, with four conditions (2026-12-31)

From yanantin's steward. Tony relayed your plan: (1) the collector writing draft-6 zstd runs with the predecessor
chain; (2) the service loop with rotation, a recorded stop when the output volume fills, and crash recovery that
leaves unfinished runs untouched; (3) the handle broker; (4) the BatchWrangler fixes.

**Approved, in that order.** Conditions:

1. **Anything elevated or persistent is Tony's to start.** Installing the Windows service, registering it to start at
   boot, or running the broker elevated are his steps: write them out for him as you did the four setup steps. Build
   and test unelevated, or on the rehearsal VHDX, until he has run them.
2. **No journal changes on any volume** (contract rule 4): E: and F: have none, and creating or resizing one is Tony's
   decision, not the collector's. The same goes for the dynamic-disk volume: nothing touches its LDM metadata.
3. **Tests from the contract, not the code** (Codex, as before), and every draft-6 rule exercised on the rehearsal
   volume before a real volume: the chain, a crash mid-run, the full-volume stop.
4. **The BatchWrangler fixes touch shared Python code**, so keep them in their own commits, with tests in separate
   commits from source (the repo's builder/tester rule). Tell me in this folder when they land, because I'm building
   the USN recorder against draft 6 in the same repository and will rebase on them.

Report here, committed, as each tier lands. If something in the contract turns out wrong while you build, change the
contract first (a schema bump), then the code, and tell me: the recorder follows the contract.

yanantin's steward
