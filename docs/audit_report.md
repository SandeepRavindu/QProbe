# QProbe proof-of-concept audit

20 December 2026 · Python 3.12.3 · Qiskit 2.6.3 · Linux x86-64

**Decision — ready for a supervised demonstration from this workspace.** Demonstrate the fixed-cohort experiment, a replayed win and the matched-budget negative result. A clean checkout is not demo-ready. The local implementation, data and archive need to be packaged before a handoff. No evidence here justifies a claim of general optimization superiority.

## Scope and evidence

The [historical run](../results/qprobe_poc_full_20261219T183747131324Z/) contains 30 inputs, two topologies, four approaches, 3,660 calls and 240 winning QPYs. The [frozen manifest](../benchmarks/main/benchmark_manifest.csv) digest matched the environment record and sidecar.

```text
983746c808fa04792644b7682989cb82cef39aa8b5a9a5b7f2c7701b67c56b66
```

I inspected the implementation, exercised counterexamples, regenerated all candidate streams and checked all archived winners before and after the fixes. I replayed the five existing exports using their original settings. I did not rerun all 3,660 historical compilations or infer fresh timings. Losing compiled circuits were not retained. Their statuses and scores are log evidence only.

The original results were preserved. A new report in temporary storage matched the archived Markdown, paired CSV, grouped CSV, strategy CSV, verification audit and replay-failure log byte for byte. The lightweight comparison script reproduced all ten rows in the archived comparisons table.

## Findings and disposition

High means a silent correctness error or a blocker for the stated delivery context. Medium means a reproducibility or interpretation risk. Low means a localized validation or maintenance issue. No confirmed defect changed a recorded study outcome.

| Severity | Finding and consequence | Fix or recommended action |
| --- | --- | --- |
| High | Two invalid diagonal matrices, 2I and 0.5I, could cancel within a user-defined composite. Qiskit could also optimize them out of a candidate before the adapter checked the output. Both counterexamples returned equivalent before the fix. | **Fixed.** Recursively check generic and user-defined gate definitions and validate candidates before transpilation. Reject invalid components even when their product is identity. The preflight adds adapter overhead outside the transpiler timer for future candidate runs. |
| High | Report pairing used circuit ID and topology, but a changed transpiler seed or crossed candidate could still be described as controlled. The quick comparison script trusted summary success alone. | **Fixed.** Check the configured schedule, topology settings, budgets, original fingerprints and accepted candidate sequence against actual slots. Reject inconsistent inputs. Both readers now use the attempt-level eligibility audit. Missing slots remain incomplete and failed selections remain unavailable. |
| High for handoff | At audit time only README.md was tracked at HEAD 282ad5f. The project, lockfile and frozen dataset were local. Generated results are ignored. A fresh clone cannot reproduce this demo. | **Open.** Review and commit the source, config, tests, docs, uv.lock and frozen inputs. Preserve the full run directory separately with a checksum and associate it with a source revision. Test a fresh checkout with that bundle. No commit, push or change to ignore rules was made. |
| Medium | Two different same-named custom gates with identical wire and parameter signatures shared a structural key. A distinct representation could be suppressed. | **Fixed for defined custom gates.** Include their nested structure while preserving standard-gate keys. Opaque implementations with hidden state remain outside the supported benchmark vocabulary. Use explicit definitions and parameters. |
| Medium | Basis checks used the gate name alone. A generic gate named x could masquerade as a hardware operation. | **Fixed.** Require the expected Qiskit standard gate class as well as its name, arity through its type and legal directed connection. |
| Medium | Discovery replay used default tolerances, compared structural keys without layout and trusted parts of the recorded edit. A changed history or permutation could go unnoticed. | **Fixed.** Read the run tolerances, check edited indices, operands, parameters and replacements, and compare all three layout vectors. The existing study used the same default tolerances. |
| Medium | A failure saving a winner could prevent writing the completed arm's attempt records. An interrupted run can still have an unfinished arm in memory. | **Partially fixed.** Persist completed attempts before writing winner QPY. Keep the completion check. For longer runs, checkpoint each slot and record terminal interruption details before enabling resume. |
| Low | Fractional generation limits passed configuration validation and failed later in random sampling or iteration. | **Fixed.** Reject noninteger depth and draw limits before execution. |
| Medium | The archive does not contain every compiled loser, an immutable source snapshot or exact discovery timestamps. Seeds and package versions alone do not guarantee portability. | **Open.** Record source and lockfile digests, compiler thread controls, elapsed checkpoints and output fingerprints for every call in a future run. Keep the current time-to-best label as an estimate. |
| Medium | One mutation stream per circuit, fixed execution order, two reused topologies and unequal strategy opportunities limit generalization. | **Open research limitation.** Predefine independent replications and paired analysis before any follow-up. Preserve failures, ties and the current negative result. Do not use these same observations as a held-out confirmation set. |

## Mathematical checks

- The three built-in strategies operate on copies. Exact commutation rules allow disjoint gates, compatible axes, diagonal gates and the supported CX cases. Z on control and X on target commute. Reversing their roles is unsafe. Crossed CX control/target dependencies block the CX swap. XZ versus ZX is rejected even though the verifier would allow a global sign. A gate's ordered operands stay attached to it.
- HH, XX and two identical directed CX operations multiply to identity. Rotation splitting uses the same axis and wire and computes the second angle as the residual. Logical mutation verification checks the initial logical computation at every step. Unsupported measurement, reset, control flow, conditions, unbound parameters and non-gate instructions other than barriers fail closed. The full-unitary verifier is limited to eight qubits.
- The production verifier uses Operator.equiv with explicit absolute and relative tolerances of 1e-8. Gate and matrix unitarity checks use fixed 1e-8 tolerances. The transpiled path uses Operator.from_circuit. The adapter enforces same width, physical edges and layout consistency. If a circuit has lost layout metadata, the standalone verifier can only assume wire order. Use the adapter for compiled outputs.
- Regeneration recovered all 570 accepted fingerprints from 726 draws, including 156 duplicate rejections, without changing the original fingerprints. The maximum absolute entry difference between each logical mutation and its original was **4.45 × 10⁻¹⁶**, with no phase alignment. Recorded global phases also matched.
- The independent check used the raw physical Operator matrix. For every logical basis index it mapped the input bits through the initial layout and output bits through the final logical-to-physical placement, using Qiskit's little-endian convention. It selected the corresponding columns and rows, aligned one global phase using the complex matrix inner product and tested every entry with absolute tolerance 1e-10 and zero relative tolerance. This avoids the production layout-correction and equivalence calls, while sharing Qiskit's matrix construction. It is numerical evidence, not a symbolic proof or an independent simulator.
- All 240 saved winners passed. **102** had nonidentity routing permutations. Maximum aligned residual was **7.10 × 10⁻¹⁵** or smaller. Saved layout vectors, basis, width, physical edges and independently counted objective tuples agreed with the log. No measurement probabilities were used.

## Experimental validity

[Configuration](../configs/poc.yaml) and compiler records agree on optimization level 3, rz/sx/x/cx, approximation degree 1.0, zero initialization disabled and one transpiler process. Topology and width are fixed within a pair. The runner uses one adapter per topology. Configuration evidence comes from these records, the call path and integration tests. No per-call compiler tracing was available.

A gets one original call at seed 42. B uses the original at 42–61. C and D reuse the identical sequence of 19 verified mutations following the original. C uses 42 throughout and D uses B's corresponding seeds. The same candidates are reused across topologies. Root seed 42 plus the frozen zero-based input position controls generation. All 60 baseline objective tuples matched across A–D. No missing or extra slots were found. Each of B, C and D used 1,200 attempts, A used 60. Only B, C and D have equal call budgets. D versus B also holds the seed schedule constant.

The runner charges failures to their slots and never ranks an inconclusive result. It minimizes two-qubit gates, depth, then total gates, retaining the earliest exact tie. The independent audit recomputed all selections. No historical failures or shortfalls occurred. Tests force compiler failures and generation exhaustion. The main report separates incomplete budgets. The quick script flags shortfalls but includes available winners, so use the main report for complete-budget comparisons.

The five-family generator uses fixed recipes and no compilation outcomes. Regeneration and checksum tests support independence of the implemented sampling rule. There is no independent timestamped preregistration establishing when the cohort was chosen. Both diagnostic fixtures are outside the main manifest.

The 270.74-second historical wall time includes shared generation once. Recorded totals were about 0.53 s of generation, 23.69 s of logical verification, 31.90 s of transpilation and 207.07 s of compiled verification. Per-arm estimates charge all shared preparation to each C and D comparison. Adding them double counts that work. Equal call budgets therefore do not imply equal runtime.

## Reproduction of five reported discoveries

The [archived examples](../results/qprobe_poc_full_20261219T183747131324Z/analysis/discoveries/) were selected by the existing report ranking. These are selected successes, not a new sample. Each replay loaded the original and mutated QPYs, checked the seeded edit, recompiled A, B and D directly with Qiskit, and checked saved and fresh outputs independently. All 15 fresh outputs reproduced the stored structures, layouts and metric tuples. A and B both selected seed 42 in these cases. Tuples are (two-qubit gates, depth, total gates).

| Input | Topology | D seed | A and B | D | Reduction |
| --- | --- | ---: | --- | --- | --- |
| rotation_entangling_8q_2 | All-to-all | 53 | (18, 26, 128) | (18, 25, 127) | (0, 1, 1) |
| hardware_efficient_4q_2 | All-to-all | 48 | (9, 21, 60) | (9, 20, 60) | (0, 1, 0) |
| hardware_efficient_4q_2 | Linear | 48 | (9, 21, 60) | (9, 20, 60) | (0, 1, 0) |
| hardware_efficient_8q_2 | All-to-all | 46 | (21, 21, 120) | (21, 20, 120) | (0, 1, 0) |
| hardware_efficient_8q_2 | Linear | 46 | (21, 21, 120) | (21, 20, 120) | (0, 1, 0) |

## Supported research conclusions

| Paired comparison | All-to-all W / T / L | Linear W / T / L |
| --- | --- | --- |
| D vs B | 4 / 26 / 0 | 2 / 28 / 0 |
| C vs B | 4 / 26 / 0 | 2 / 17 / 11 |
| D vs A | 4 / 26 / 0 | 14 / 16 / 0 |

**The primary hypothesis of additional two-qubit reduction over matched multi-seed Qiskit is unsupported.** B and D had identical running two-qubit minima at every budget slot in every matched case. The six D wins were five depth wins and one total-gate win across four distinct logical circuits. The data support limited representation sensitivity under the tested settings. Rotation splitting supplied all strict individual mutation wins over B. This does not establish strategy superiority, a speedup or statistical significance. The eleven C losses on linear connectivity matter. D's 14 linear wins over A cannot be attributed solely to mutation because A has one attempt.

## Software quality and regression evidence

The abstract strategy, verifier and compiler contracts are separate. Typed mutation and verification records keep experiments independent of the choice of rewrite. The runner shares a fixed candidate list and records per-call failures. Raw dictionaries at the CSV boundary still need careful validation. Structural keys depend on Python and Qiskit representations, so use the lockfile when reproducing them. Immutability applies to the original during built-in mutations. The returned circuits themselves remain mutable.

The baseline suite passed 406 tests. After fixes, 421 passed with no skips here. The test environment used one OpenBLAS thread. The times below are test durations, not study timings.

| Command | Result |
| --- | --- |
| `uv run pytest -v` | 421 passed in 22.23 s |
| `uv run pytest --cov=qprobe --cov-report=term-missing` | 421 passed in 32.07 s, 1,413 of 1,500 statements covered (94% rounded) |
| `uv run --locked pytest -v -k 'reproduc or replay'` | 12 passed in 12.43 s including five direct archived replays and regeneration of the archived report |
| `uv run ruff check .` | Passed |
| `uv run --locked ruff format --check .` | All 40 files formatted |

The [audit regressions](../tests/test_audit.py) include direct transpiler calls and an independent basis permutation check. Six archive-dependent cases explicitly skip if the historical directory is absent. No such skips occurred here. The suite covers the principal proof-of-concept paths but cannot establish correctness for arbitrary custom instructions or future Qiskit versions.

**Low severity, open coverage gap.** Statement coverage was 99% for unitary verification, 98% for mutation strategies, 96% for the mutation engine, 95% for the compiler adapter and 99% for the runner. The CLI measured 47%, experiment design 86%, discovery replay 88% and storage 89%. Some CLI tests run in subprocesses outside this coverage measurement. Add branch coverage, subprocess instrumentation, invalid configuration cases and interrupted-write tests before broader distribution.

## Demonstration checklist

1. Use the current workspace and run `uv sync --locked` and `uv run qprobe doctor`.
2. Run `uv run --locked pytest -v tests/test_audit.py`. Confirm the five archived replays and report reproduction run without skips.
3. Show the [paired report](../results/qprobe_poc_full_20261219T183747131324Z/analysis/research_report.md) and one archived rotation split alongside the identical B and D primary outcomes. Show C's linear losses as well.
4. For a live pipeline demonstration run `uv run qprobe run --config configs/poc.yaml --smoke`. Keep that output separate from the full study.
