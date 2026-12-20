# teachlint · An Instructional-Design Quality Workbench

> **The judgment is deterministic; the right to change it stays with the human.**

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.10%2B-blue.svg)](pyproject.toml)

**teachlint** takes an instructional design, finds where it does not hold together,
points at the **exact table, row and column** in the original document, and lets a
human fix it by hand. After saving, the system writes the change back into the
document, re-extracts, re-judges, and records every action as evidence.

It does not generate. It does not rank. It answers one question:
**where does this design break down, on what authority, and in which cell should it be fixed?**

The full system design is in **[DESIGN.md](DESIGN.md)**.

---

## Quick start

```bash
pip install -e .               # core needs no extra dependency
pip install fastapi uvicorn    # only for the browser workbench

teachlint serve                # starts the workbench, opens the browser
```

On Windows you can also double-click **`启动teachlint.cmd`**.

During a demo you need **no API key and no network**: the decision layer issues
zero model calls.

The command line works too:

```bash
teachlint audit  design.docx --out report.md   # extract → judge → report
teachlint check  spec.json                      # judge an existing extraction
teachlint web    design.docx --out report.html  # single-file web report
teachlint rules                                 # list the seven rules
```

---

## Core: three rules of human-in-the-loop

The most common misunderstanding of "human-in-the-loop" is that it means two
buttons on a screen: accept and reject.

| Source | Finding | Design consequence |
|---|---|---|
| edtech.dev AIED knowledge base | Formal accept/reject is not human judgment | A two-button UI is not enough |
| Liu et al. (2026), 303 teachers | 49.2% marked nothing; d′ = 0.287 | They were *unwilling to mark*, not unable to see — marking cost must drop |
| Perez et al. (2026), 1,226 reports | Review cycle 5 months → 2 months; 30–60 min → 15 min per report | AI should verify and judge, not draft |

So the system holds to three hard rules:

1. **No one-click accept.** AI reference text only ever lands in the editor,
   **never in the document**. The human can use all of it, half of it, or none of it.
2. **Anchors must be genuinely editable.** You change a cell in the original
   document, not a field in a database.
3. **Rejecting requires a written reason.** An empty reason is refused —
   without one you cannot tell "did not notice" from "chose not to mark".

---

## Four modules

| Module | What it does | Key output |
|---|---|---|
| ① Design audit | Extract → seven deterministic rules → annotations that jump back to the source | Finding list + anchor + authority |
| ② Implementation | Audited design → learner task cards | Steps, deliverables, rubric; **tools blocked by R5** |
| ③ Learning feedback | Learner submits → deterministic rubric-coverage pre-scoring → teacher review | Per-dimension coverage and what is missing |
| ④ Learning trajectory | Edits and rejections aggregated into a trajectory | Score curve, rejection-reason analysis, pre/post gain |

What binds all four is **edit-and-learn as one**: the same action is both a
quality improvement and learning evidence.

---

## Decision layer: seven rules, zero model calls

| Rule | Name | Checks |
|---|---|---|
| R1 | Goal–assessment alignment | Every concrete goal is covered by some assessment; no assessment points at a non-existent goal |
| R2 | Coverage of Gagné's five learning-result types | Verbal information / intellectual skills / cognitive strategies / psychomotor skills / attitudes |
| R3 | Activity–goal alignment | Every goal is carried by at least one activity |
| R4 | Activity–feedback alignment | Every activity has a feedback loop |
| R5 | Tool backflow into content | Tools reach content **and** assessment, not just a resource list |
| R6 | Assessor-role backflow | States who assesses and that tools are only auxiliary evidence |
| R7 | Activity–scaffold landing | Declared scaffolds have a landing mechanism |

The decision layer calls no model, so **the same design always yields the same
report** — a hard requirement in instructional assessment, and the precondition
for reproducibility and regression testing.

This decoupling is not new: ES-LLMs (AIED 2026) and AI-PAL (Appl. Sci. 2026)
both propose *"decoupling deterministic pedagogical decision-making from natural
language generation"*. Both target the learner side; the instructional-design
side had far fewer implementations.

---

## Standard framework: cited · extensible · openly incomplete

The standard is not "our own opinion", so it stands on three mechanisms:

- **Cited** — six dimensions, eight criteria, each with an authoritative source
  (Biggs' constructive alignment, Gagné's learning-result types, Black & Wiliam's
  formative assessment, Wood-Bruner-Ross' scaffolding, Messick's validity,
  UNESCO's AI competency framework for teachers, …)
- **Extensible** — anyone can propose a new criterion into a pending-review list
- **Openly incomplete** — what v1 does *not* cover is printed openly
  (pre-test diagnostics, data and privacy boundaries, teacher development feedback,
  cross-disciplinary realism, motivation design, course-level alignment)

Rules that get rejected repeatedly show up in a **rule-health** view — this is
how the blind-spot table grows out of real use rather than being written once.

---

## Real numbers

Sample: *Instructional Design for the Mooc Teaching-Design Capacity Training
Course (optimised edition, assessment-design revision)* — 104 paragraphs, 20 tables.

| State | Score | Findings |
|---|---|---|
| Original refined draft | 88.9 | 5 |
| After one hand-edited cell, re-judged | 93.3 | 3 |
| After hand-editing the rest | 100 | 0 |

Three-state comparison (the degradation script reproduces six classic
"raw LLM output" defects):

| State | Score | Severe | Medium |
|---|---|---|---|
| Original design | 100 | 0 | 0 |
| Programmatically degraded | 61 | 2 | 38 |
| Repaired via rule templates | 100 | 0 | 0 |

---

## Technical notes

| Property | Approach |
|---|---|
| Zero-dependency decision layer | Standard library only; docx parsing, writing and cell patching all self-implemented |
| Zero model calls | Demo works offline; burns no quota; results reproducible |
| Real anchors | Findings resolve to table/row/column, and edits patch actual docx cells |
| Handwriting layer | Pointer Events, self-built, ~390 lines, zero dependencies |
| Architecture | Single agent with three role prompts (instructional-design expert / assessment expert / mentor), not multi-agent debate (10× the call volume) |
| Storage | SQLite under `~/.teachlint/` |

---

## Layout

```
teachlint/
  model.py       DesignSpec intermediate representation (with source cells)
  heuristic.py   Rule-based extraction
  docx_reader.py / docx_writer.py / patch.py   docx read, write, cell patch
  rules.py       The seven deterministic rules
  standards.py   D1–D6 dimensions / C1–C8 criteria / blind-spot list
  repair.py      Per-rule repair templates (each rule carries "how to fix it")
  advice.py      Reference-text generation (batch + cache + template fallback)
  anchors.py     Anchors: finding → source cell
  trajectory.py  Learning-trajectory aggregation
  tasks.py       Task-card generation
  learner.py     Deterministic rubric-coverage pre-scoring
  store.py       SQLite storage
  app.py         FastAPI routes
  cli.py         Command line (including serve)
  static/        index.html / app.js / style.css / ink.js
```

---

## Related work

This system does **editing** — a human changes the design and learns from it.
*"Who Knows Instructional Design Better? A Comparative Study of LLM and
Multi-Agent Text Evaluation Modes"* (Modern Educational Technology, 2026,
DOI 10.3969/j.issn.1009-8097.2026.05.010, East China Normal University and
Southwest University) does **evaluation** — comparing three evaluation modes
against the SLPAI / SLPRI rubric. They are different stages of the same chain.

On the generation side, see [Instructional Agents](https://github.com/DaRL-GenAI/instructional_agents)
(MIT, EACL 2026). This repository forks it and wires the audit gate in as a
problem-tracing and integration case; but teachlint is a **standalone system**
and the main demo does not run that project's generation flow.

---

## License

MIT — see [LICENSE](LICENSE).
