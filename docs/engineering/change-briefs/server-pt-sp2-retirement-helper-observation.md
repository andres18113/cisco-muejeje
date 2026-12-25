# SP-2 E11 retirement helper observation

Risk L covers owned-process retirement and the meaning of exit evidence. The
isolated checkout `/tmp/cisco-sp2-e11-retirement-e0570ee` began clean on
`fix/sp2-e11-retirement` at `e0570ee192c116addf8d961fd2cb6eea8f309eec`.

E11's immutable retirement attempt (SHA-256
`ea8344f69cebdc02ffb50a6ab2d554af352d89b60c94d5e58f7089577b06774f`)
records the restored workspace and observed exit of PID 27808. Five successful
censuses identified helper PID 26356 by parent, creation ticks, executable and
`--progress-bar-server` command. The sixth kept the same PID, parent and ticks
but returned empty strings for executable and command. The stateless classifier
called it foreign and stopped the wait. The later empty census is a separate
observation. The episode's original refusal remains historical evidence.

| Requirement | Acceptance evidence |
| --- | --- |
| Continue the existing bounded, read-only post-exit wait when an already proved helper loses one or both text fields. | An offline CLI retirement with the E11 sequence keeps the incomplete row and continues until its own successful zero census. No helper effect is sent. |
| Bind continuity to exact PID, parent and creation ticks, with a prior complete helper observation in the same uninterrupted sequence. Refuse conflicting nonempty text or ambiguous newcomers. | Negative controls change the PID, parent, ticks, image or command, or remove the complete prior observation. A failed census breaks continuity and a helper still present at the deadline still withholds exit. |
| Validate retained census semantics independently of the recorded role and final count. | Offline evidence checks replay the raw rows and reject forged roles, broken continuity, and absent or inconsistent terminal zero. Older exit records without the census field retain their existing validation. |

The CLI keeps raw census values and uses a pure application rule to attribute
continuing helpers. The evidence validator uses the same rule to derive roles
from each reading. Continuity is scoped to one post-exit wait and a helper that
remains visible across readings. The established single-census attribution
rule continues to decide fresh observations. Only a helper observation with
both text fields present can seed continuity. Window selection, launch identity,
prompt response, close and force authorization, wait budget, and persistence
are outside this change. An incomplete helper observation can extend observation
within the existing bound. It grants no process-control authority and cannot
establish absence.

Verification starts with a failing CLI regression and failing evidence
controls, then covers affected retirement, process evidence, cohort parsing,
and commissioning tests with injected observations. Repository verification
covers the quality gate, offline suite, and docs build. Native reruns,
publication, exact-commit CI and independent audit are outside this offline
increment. Prior native evidence is read-only.

The initial offline run reproduced the refusal and evidence-validation gaps
(seven failing cases). The corrected focused regression group passed all 16
cases. An offline replay fed the six original E11 censuses into the wait and
injected a terminal zero. The original incomplete row stayed counted and the
validator accepted the simulated sequence. The real E11 attempt still reports
an unobserved cohort exit and retains the SHA-256 above. Semantic checks passed
for all 130 archived exit records paired with their launch records.
