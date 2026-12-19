# teachlint · A Deterministic Gate for Multi-Agent Instructional-Design Pipelines

> Generators produce. It decides whether what they produced holds together — and that decision depends on no model at all.

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

**teachlint** is an instructional-design quality auditor for real teaching scenarios. It runs as a **plug-in** behind the ADDIE multi-agent course-generation pipeline of the open-source project [Instructional Agents](https://github.com/DaRL-GenAI/instructional_agents) (MIT, EACL 2026).

The full system design is in **[DESIGN.md](DESIGN.md)**.

---

## The problem it solves

Generating an instructional design with an LLM is no longer hard. The systems that actually run are almost all **multi-stage, multi-agent relay races**: goal design, resource assessment, syllabus design, assessment planning — each written by a different AI role, each taking the previous role's output as input.

That architecture has an inherent failure mode: **the seams between stages break, and the pipeline never reports an error.**

```
Instructional goals → Resource assessment → Learner analysis
                   → Syllabus design → Assessment planning → Final exam design
```

- The goal role wrote 5 objectives; the assessment role covered only 4 — the fifth is never checked.
- The resource role listed 5 tools; the teaching role used them, the assessment role used none.
- The activity role designed 10 activities, 8 of them with no feedback element.
- The assessment role wrote "see LO9" — but the goal role only went to LO5.

The deliverable still *looks* complete: six documents, tidy sections, a beautiful rubric. **But "looks fine" and "is fine" are two different things.**

teachlint turns these into **executable checks**, producing a finding list localised to individual entries, each linked back to the source text.

---

## Core design: judgement by rules, expression by model

| Layer | What it does | Uses |
|---|---|---|
| Extraction | Reads the document / Markdown into structured entries (goals / activities / assessments / tools) | LLM path, or a zero-dependency rule-based path |
| **Judgement** | **Applies 7 consistency rules, emits a score and a finding list** | **Pure code, zero model calls** |
| Advice | Writes concrete repair actions for each deterministic finding | LLM (optional) |

Because the judgement layer calls no model, **the same design always yields the same report** — a hard requirement in assessment settings.

This "decoupling" architecture is not new: ES-LLMs (AIED 2026) states it as *"decoupling deterministic pedagogical decision-making from natural language generation"*; AI-PAL (Appl. Sci. 2026) uses the same pattern. **Both operate on the student side — no teacher-side implementation existed** (one hit across a full GitHub search, and it was unrelated).

The *content* of the rules comes from classic instructional-design theory (Gagné's five outcome types, constructive alignment, formative assessment, scaffolding) — that is the foundation, not the contribution. The contribution lies in the architectural split, the landing site, and the deployment shape.

---

## The seven rules

| Rule | Name | Checks |
|---|---|---|
| R1 | Goal–assessment alignment | Every specific objective has assessment coverage; no assessment points at a non-existent objective |
| R2 | Gagné category coverage | All five learning-result types (verbal / intellectual / cognitive strategy / psychomotor / attitude) have objectives *and* assessments |
| R3 | Activity–goal alignment | Every objective is carried by at least one learning activity |
| R4 | Activity–feedback alignment | Every activity has a feedback element |
| R5 | Tool back-flow into content | Tools reach actual content **and** assessment, not just the resource list |
| R6 | Assessor-role back-flow | It is stated that tools are supporting evidence only and do not replace teacher or peer judgement |
| R7 | Activity–scaffold grounding | Activities claiming scaffold support have a carrier for it |

Rule weights and on/off switches live in `rules_config.json`; the community can propose changes (`teachlint init-config` writes a template).

---

## Interface: findings jump back to the source

The report is a **single-file HTML** — open it in a browser, install nothing.

Left pane: rule health table and finding list. **Click a finding and the right pane jumps to the matching row in the original document and highlights it**, together with the entries involved, the reasoning, and the repair advice. Cross-table findings (e.g. R5) additionally list the related tables, so you can see that the tool column really is empty.

The same renderer is embedded inside the host application's UI — that is part of running as a plug-in.

---

## Quick start

```bash
pip install -e .

# zero-dependency path (no API key needed)
teachlint check spec.json
teachlint web design.docx --out report.html

# with model extraction and repair advice
cp .env.example .env        # fill in your API key
teachlint extract design.docx -o spec.json
teachlint audit design.docx --out report.md

teachlint rules              # list the rules
teachlint init-config       # write a rule-config template
```

Zero-dependency claim: two dependencies only, `requests` and `click`. `.docx` parsing and generation are implemented on `zipfile` + `xml` from the standard library — no `python-docx` required.

---

## Running as a plug-in on Instructional Agents

```bash
git clone https://github.com/hxt1217/instructional_agents.git
cd instructional_agents
pip install -r requirements.txt
pip install -e ../teachlint        # this tool

python api_server.py               # backend :8000
python -m http.server 8080         # frontend :8080
```

Open http://localhost:8080 and paste your API key at the top of the page (stored in the browser only), then start a generation. **When the task completes, a "Design QA (teachlint)" panel appears below the pipeline**, with the interactive audit report embedded.

Change footprint: **14 files, +663 lines, 0 lines deleted from upstream core code.**

| Location | Change |
|---|---|
| `src/teachlint_gate.py` | Reads the 6 ADDIE outputs in `exp/<name>/`, extracts, audits, emits the report |
| `api_server.py` | Adds `POST /api/course/audit/{task_id}` (JSON) and `GET` on the same path (HTML) |
| `frontend/app.js` | Adds `loadAudit()`, auto-pulling the QA result once generation completes |
| `frontend/index.html` | Adds the "Design QA (teachlint)" panel |
| `tests/fixtures/demo_addie/` | Test fixtures in ADDIE output format (with deliberately planted cross-stage breaks) |

---

## Measured results

**A real instructional-design document** (a teacher-training course design, 20 tables, hand-revised over several rounds):

```
Score 88.9/100   goals 5 / activities 18 / assessments 21 / tools 7
OK R1 Goal–assessment alignment    coverage 100.0%   issues 0
OK R2 Gagné category coverage      coverage 100.0%   issues 0
OK R3 Activity–goal alignment      coverage 100.0%   issues 0
OK R4 Activity–feedback alignment  coverage 100.0%   issues 0
!! R5 Tool back-flow               coverage  28.6%   issues 5
     [medium] Tool "T2" not carried into the assessment design
     [medium] Tool "T3" not carried into the assessment design
     [medium] Tool "T5" not carried into the assessment design
     [medium] Tool "T6" not carried into the assessment design
     [medium] Tool "T7" not carried into the assessment design
OK R6 Assessor-role back-flow      coverage 100.0%   issues 0
OK R7 Activity–scaffold grounding  coverage 100.0%   issues 0
```

Human review of this document raised none of these five points — the tools do appear in the teaching content, so an eye reads them as "used", but nobody re-checks whether each one reached the assessment design. **Omissions are harder to spot than errors.**

**ADDIE pipeline output**: score 39.0/100, 28 cross-stage breaks found (objectives with no assessment coverage, an assessment referencing a non-existent LO9, 5 tools that never reach the assessment, 8 activities without feedback, 6 assessments without a stated assessor). **None of these makes the pipeline error out.**

**Three-state comparison** (programmatic degradation, fully reproducible): hand-revised original 88.9 → bare-AI shape 61.0 → 100.0 after applying the audit's repair advice.

---

## Relation to related work

| Work | What it does | Relation to teachlint |
|---|---|---|
| [Instructional Agents](https://github.com/DaRL-GenAI/instructional_agents) (EACL'26, MIT) | ADDIE multi-agent course-material generation | **Host** — teachlint plugs in behind it as a QA gate |
| [ES-LLMs](https://github.com/nizamkadirteach/aied2026-es-llms) (AIED'26, MIT) | Deterministic orchestrator + BKT + LLM renderer | **Architectural sibling** (decision by rules, expression by model); its evaluation protocol is borrowed here |
| [AI-PAL](https://www.mdpi.com/2076-3417/16/23/11954) (Appl. Sci. 2026) | Mastery-driven adaptive learning | Same pattern, but **on the student side** |
| [OpenMAIC](https://github.com/THU-MAIC/OpenMAIC) (MIT) | Multi-agent interactive classroom | **Complementary** — classroom on the student side; teachlint guards design quality on the teacher side |
| [DeepTutor](https://github.com/HKUDS/DeepTutor) (Apache-2.0) | Personalised learning assistant (3-tier memory) | **Complementary** — learning on the student side; teachlint guards consistency on the design side |

**Positioning in one line**:

> teachlint is a deterministic quality gate on a multi-agent instructional-design pipeline.
> Generators produce; it decides whether what they produced is internally coherent —
> and its judgement depends on no model at all.

---

## Roadmap

- [x] v0.1 Deterministic rule engine (7 rules), dual docx extraction paths, interactive HTML report
- [x] v0.2 Markdown extraction path (for ADDIE outputs), fused into the EACL'26 upstream project as a QA gate
- [ ] v0.3 Tool-name normalisation, extraction-accuracy evaluation set
- [ ] v0.4 Rule-set proposal flow and community governance
- [ ] v0.5 Auto-repair loop: finding → suggestion → regenerate → re-audit
- [ ] v0.6 Human–AI comparison experiment and public evaluation set

## Citation

If this tool is useful for your research or teaching, please cite it. See `CITATION.cff`.

## License

MIT. Upstream Instructional Agents is MIT as well; this project ships as a plug-in and modifies no upstream core code.
