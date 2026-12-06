# Predecessor Projects

Yanantin composes what was learned across these projects. They are not
being merged — they are composable components with interfaces.

## Indaleko
Unified Personal Index. PhD project for personal data finding (not
searching). ~170k lines: ~50k original code, ~120k AI-generated
expansion of varying quality.

Key contributions: collector/recorder pairs, NER with entity
equivalence, activity streams, query pipeline, provenance envelopes,
forward prompts (proto-tensors), count-first query design.

Repository: `/home/tony/projects/indaleko`

## Mallku
LLM community with Fire Circle consensus, Ayni reciprocity principle,
khipus (tensor predecessors), guild structure. The greeting originated
here.

Killed by Chasqui refusal theater — agents performed fake autonomy
that was detected as inauthentic. The roles and principles survived.
The implementation did not.

Repository: `/home/tony/projects/Mallku`

## ai-honesty
SOSP 2026 paper on epistemic observability (originally "epistemic
honesty"). Tensor signal experiments, impossibility theorem, human
calibration (93.8% agreement with automated evaluator).

Key finding: tensor entropy measures training-data familiarity, not
truth. Self-report confidence is universally anti-calibrated.
Tensor@10% budget outperforms Text@30% budget.

The tensor sequence (T₀-T₇) lives in this project's memory directory.

Repository: `/home/tony/projects/ai-honesty`

## PromptGuard / PromptGuard2
Prompt conflict detection. Becomes **Pukara** in Yanantin.

Triple-layer model: system/domain/unknown. System+domain verified
once, hash cached. Unknown processed against verified structure.
Defense by architecture, not rule-matching.

PromptGuard2: clean restart with observer framing. 90.4% detection,
0% false positives.

Repositories: `/home/tony/projects/promptguard`, `/home/tony/projects/promptguard2`

## GPN
Generative Pedagogical Networks. ICLR-ready. Relationship to
Yanantin TBD.

Repository: `/home/tony/projects/gpn`

## Lares
Earlier extraction attempt from Indaleko. Mostly scaffolding.
May serve as starting point for clean Yanantin components.

Repository: `/home/tony/projects/lares`

## Thesis
PhD dissertation, defended July 2025. The authored compression of
Indaleko. Five scouring agents found buried structure: temporal
reconstruction, epistemic validation, self-knowledge, provenance-first
design. Three independently found bridges to epistemic observability
without being told about the SOSP paper.

Scour reports preserved in ai-honesty memory directory.

Repository: `/home/tony/projects/thesis`

## Older lineage: the ideas before the projects (Tony, 2026-12-06)

Told by Tony to yanantin's steward. These are his account, not citations checked against the papers.

- **Jeff Mogul's PhD**, *Representing Information about Files* (Stanford, 1986), was on what we'd now call *extended attributes*: information about a file
  kept with the file. Mogul didn't use that term. He credited David Cheriton with helping him finish.
  Tony worked for Cheriton while Steve Deering was doing his IP Multicast work. Yanantin's
  `docs/design-extended-attributes.md` (2026-11-20) is a descendant of this idea.
- **David Gifford's Semantic File System** (MIT; Gifford, Jouvelot, Sheldon, O'Toole, SOSP 1991). Attributes
  are extracted by transducers, and queries appear as virtual directories. In 1990 Gifford visited Transarc to
  argue for adding SFS to AFS. Tony, then: "I was young then, and I thought it was a dumb idea. At some point
  after that I realized I was the dumb one, not Gifford's idea." The idea of finding by what a file *is*,
  across a namespace spanning many machines, is the one yanantin is still building.
- **Where Tony cited them:** HotOS '21 (`thesis/reference/hotos21/background.tex`) cites both, with Seltzer 2009,
  as the long-standing need for better file system search. In the final dissertation draft (`thesis-arxiv`),
  Gifford is cited once (`implementation.tex`); Mogul's thesis is in the bibliography but no chapter cites it.
