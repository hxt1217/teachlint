# teachlint · Instructional Design Consistency Auditor

> The QA layer for AI-generated instructional designs.
> Judgement is deterministic; the LLM only extracts and suggests fixes — so the same design always yields the same report.

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

[中文文档](README.md) · English

---

## Why

Dozens of open-source projects can now generate instructional designs with LLMs —
[Instructional Agents](https://github.com/DaRL-GenAI/instructional_agents) (497★, EACL'26),
[OpenMAIC](https://github.com/THU-MAIC/OpenMAIC) (47.5k★, JCST'26),
[DeepTutor](https://github.com/HKUDS/DeepTutor) (67.7k★), and more.

Almost none of them will tell you **where the generated design does not hold together.**

Typical mismatches:

| Symptom | Consequence |
|---|---|
| Three objectives, only two covered by assessment | The third is never assessed; the outcome is unverifiable |
| No assessment for the *cognitive strategy* category | Teaching drifts toward recall; thinking training never lands |
| Learning activities with no feedback loop | The activity is not a verifiable learning episode |
| The AI tool appears only in the resource list | "Resources and content are two sheets" — the tool never really lands |
| No statement of who owns the judgement | AI output gets mistaken for the verdict |

teachlint turns these into **executable checks**, producing a finding list localised to
individual entries plus concrete repair advice.

## How it works

```
Instructional design document (.docx / .md / .txt)
        │
        ├─ EXTRACTION ─────────────────────────────────────┐
        │   LLM path:    llm.chat_json()      (generic)   │  produces
        │   Rule path:   heuristic.extract_heuristic()     │  DesignSpec
        │                (zero-dependency, table-driven)  │  (goals/activities/
        │                                                 │   assessments/tools)
        ▼                                                 │
   ┌──────────────┐                                      │
   │ RULE ENGINE  │  rules.py — deterministic, no LLM calls  │
   │ 7 consistency │  reproducible · unit-testable ·        │
   │ rules        │  configurable weights                  │
   └──────┬───────┘                                      │
          ▼                                              │
   Audit report (score + findings + per-rule coverage) ◄──┘
          │
          └─ REPAIR LAYER: LLM proposes a concrete action per finding
```

**Key design decision**: the extractor *transports*, it does not *repair*.
Wrong goal references and missing feedback sections in the source document must be
carried through faithfully — otherwise the rule engine can never detect a problem,
and the audit would be worthless.

The full system design (requirements, architecture, data structures, rule design, experiments, limitations) is in [DESIGN.md](DESIGN.md).

## The seven rules
| Rule | Name | Checks |
|---|---|---|
| R1 | Goal–assessment alignment | Every specific objective has assessment coverage; no assessment points at a non-existent objective |
| R2 | Gagné category coverage | All five learning-result types (verbal / intellectual / cognitive strategy / psychomotor / attitude) have objectives *and* assessments |
| R3 | Activity–goal alignment | Every objective is carried by at least one learning activity |
| R4 | Activity–feedback alignment | Every activity has a feedback element |
| R5 | Tool back-flow into content | Tools reach actual content and assessment, not just the resource list |
| R6 | Assessor-role back-flow | It is stated that tools are supporting evidence only and do not replace teacher or peer judgement |
| R7 | Activity–scaffold grounding | Activities claiming scaffold support have a carrier for it |

Rule weights and on/off switches live in `rules_config.json`; the community can propose changes.

## Quick start

```bash
pip install -e .

cp .env.example .env      # then fill in your API key

# audit a design document
teachlint audit design.docx --provider deepseek --out report.md

# extract only (then audit offline)
teachlint extract design.docx -o spec.json

# audit an existing spec — no API key needed
teachlint check spec.json

# list all rules
teachlint rules
```

Only two dependencies: `requests` and `click`. `.docx` parsing is implemented on
`zipfile` + `xml` from the standard library — no `python-docx` required.

## Worked example

On a **heavily hand-revised** teacher-training course design (20 tables):

```
Score 88.9/100   goals 5 / activities 18 / assessments 21 / tools 7
OK R1 Goal–assessment alignment    coverage 100.0%   issues 0
OK R2 Gagné category coverage      coverage 100.0%   issues 0
OK R3 Activity–goal alignment      coverage 100.0%   issues 0
OK R4 Activity–feedback alignment  coverage 100.0%   issues 0
!! R5 Tool back-flow               coverage 100.0%   issues 5
     [medium] Tool "T2" not carried into the assessment design
     [medium] Tool "T3" not carried into the assessment design
     [medium] Tool "T5" not carried into the assessment design
     [medium] Tool "T6" not carried into the assessment design
     [medium] Tool "T7" not carried into the assessment design
OK R6 Assessor-role back-flow      coverage 100.0%   issues 0
OK R7 Activity–scaffold grounding  coverage 100.0%   issues 0
```

The document is already clean, yet five tools still sit in the resource list without
entering the assessment design — exactly the kind of gap human review misses and
a machine check does not.

### Reproducing this comparison

The degradation is **programmatic**: every change is hard-coded in the script,
so the three scores come out identical on every run — no LLM randomness involved.

```bash
# point it at any instructional design document
python demo_experiment.py --doc your_design.docx

# or use the environment variable
set TEACHLINT_SAMPLE_DOC=your_design.docx
python demo_experiment.py
```

Results land in `out/`: `demo_report_original.md` (hand-revised original),
`demo_report_degraded.md` (the bare-AI shape), `demo_report_fixed.md` (after
applying the audit's repair advice), and `demo_comparison.md` (the side-by-side summary).

## Relation to related work

| Work | What it does | Relation to teachlint |
|---|---|---|
| [Instructional Agents](https://github.com/DaRL-GenAI/instructional_agents) (EACL'26) | ADDIE multi-agent course-material generation | **Complementary** — teachlint audits what it produces |
| [OpenMAIC](https://github.com/THU-MAIC/OpenMAIC) (JCST'26) | Multi-agent interactive classroom generation | **Complementary** — student side vs. teacher side |
| [DeepTutor](https://github.com/HKUDS/DeepTutor) | Personalised learning assistant (3-tier memory) | **Complementary** — learner side vs. design side |
| [AI-PAL](https://www.mdpi.com/2076-3417/16/23/11954) (Appl. Sci. 2026) | BKT-driven adaptive learning | Same architectural idea (deterministic decision layer + LLM as surface realiser), but **student-side tutoring** |
| [ES-LLMs](https://github.com/nizamkadirteach/aied2026-es-llms) (AIED 2026) | Deterministic orchestrator + BKT + LLM renderer | Same idea; **no teacher-side design-quality implementation exists** — teachlint applies "decision by rules" to design consistency |

> **Positioning**: teachlint is the QA stage of the instructional-design pipeline.
> Generators produce; teachlint judges whether what they produced is internally coherent —
> and its judgement depends on no model at all.

## Roadmap

- [x] v0.1 Deterministic rule engine (7 rules)
- [x] v0.1 Dual extraction paths (LLM generic / rule-based zero-dependency)
- [ ] v0.2 Configurable rule set + community proposal flow
- [ ] v0.3 Evaluation set: before/after comparison across multiple generators
- [ ] v0.4 Auto-repair loop: finding → suggestion → regenerate → re-audit
- [ ] v0.5 Plug into generators (Instructional Agents et al.) as a downstream checker

## License

MIT
