# QProbe through one real circuit

**How can adding a gate make the compiled circuit shallower?** For `hardware_efficient_4q_2`, splitting one Y rotation increased logical depth from 12 to 13. Under the same Qiskit settings and seed, compiled depth fell from 21 to 20. Both compiled circuits had 60 gates and 9 CX gates. This guide follows that result from the frozen input to the final comparison.

The numbers come from [the full study](../results/qprobe_poc_full_20261219T183747131324Z/). The linked study files are local artifacts. The runnable example at the end needs only the frozen benchmark and the installed package.

## Two ways to read the pipeline

The eight sections follow the order in which the project was built. A study runs them in a different order. The verifier is called more than once, and the analysis module can describe logical or compiled circuits.

```text
Prepare environment (1) → load frozen benchmarks (6)
                                  │
                       Experiment runner (7)
                                  │
                  ┌───────────────┴─────────────────┐
                  │                                 │
          Original input                    Propose an edit (4)
                  │                                 │
                  │                       Verify against original (3)
                  │                                 │
                  │                         Remove duplicates (4)
                  └───────────────┬─────────────────┘
                                  │
                    Compile for one topology (5)
                                  │
               Validate hardware and extract metrics (2, 5)
                                  │
                 Check unitary with layout correction (3)
                                  │
                 Record attempts and select the best (7)
                                  │
                      Pair and report results (8)
```

The arrows describe data flow. The runner generates the entire pool before compilation. No compiler score feeds back into the generator. The engineering audit is a separate check of these eight stages.

## 1. Reproducible project infrastructure

**Question.** Can we repeat a test without silently changing the compiler?

The [project configuration](../pyproject.toml) defines Python 3.12, runtime packages, testing tools and the CLI. [uv.lock](../uv.lock) records the resolved dependency versions. The archived run used Python 3.12.3 and Qiskit 2.6.3. The lockfile does not fix the CPU, operating system, Python patch release or thread scheduling.

Run these commands at the repository root.

```bash
uv sync --locked
uv run --locked qprobe doctor
uv run --locked qprobe analyze
```

The [CLI](../src/qprobe/cli.py) builds a two-qubit circuit with H on q0 and CX from q0 to q1. The doctor command checks local transpilation. The analyze command prints its 17 descriptors. A successful doctor check establishes that local compilation works. A full study still needs input validation and comparison tests.

**Output.** A working environment and installed command. The environment file of each experiment records versions, the manifest digest and selected thread settings.

## 2. Circuit feature extraction

**Question.** What changed structurally, and how will we measure it?

[features.py](../src/qprobe/analysis/features.py) receives a QuantumCircuit and returns a typed CircuitFeatures record. [structure.py](../src/qprobe/analysis/structure.py) provides three views.

- The ordered instruction list records exactly which gate was written where. The random strategies inspect this list.
- The directed acyclic graph (DAG) connects operations through their qubit or classical wires. It shows dependencies and parallelism. A DAG path is different from a wire in the hardware connectivity graph.
- The weighted undirected interaction graph connects qubits that participate in a common gate. It summarizes frequency but loses control direction and operation order. The engine does not use it to select mutations.

Only top-level Qiskit Gate objects count as gates. Measurements, resets and barriers do not add gate counts. A barrier can still constrain parallel execution. Depth uses Qiskit's filtered scheduling. Two-qubit depth charges only gates on exactly two wires. A three-qubit gate counts once in the 3+ category and contributes all three unordered pairs to the graph.

### All 17 features for the worked example

| Feature | Original logical input | Mutated logical input |
|---|---:|---:|
| Qubits | 4 | 4 |
| Total gates | 33 | 34 |
| Single-qubit gates | 24 | 25 |
| Two-qubit gates | 9 | 9 |
| Gates on at least three qubits | 0 | 0 |
| Depth | 12 | 13 |
| Two-qubit depth | 6 | 6 |
| Gate frequencies | RY 12, RZ 12, CX 9 | RY 13, RZ 12, CX 9 |
| Rotation gates | 24 | 25 |
| CX | 9 | 9 |
| CZ | 0 | 0 |
| SWAP | 0 | 0 |
| Two-qubit fraction | 9/33 = 27.27% | 9/34 = 26.47% |
| Distinct interaction edges | 3 | 3 |
| Mean degree | 1.5 | 1.5 |
| Maximum degree | 2 | 2 |
| Density | 0.5 | 0.5 |

The three rounds each use the bonds 0–1, 1–2 and 2–3 once. Every edge has weight 3. The four degrees are 1, 2, 2, 1. The mean is 6/4. Three of six possible edges exist, giving density 0.5. An isolated wire would remain a node of degree zero.

Notice how the two-qubit fraction falls despite an unchanged CX count. The denominator grew. This illustrates why the study ranks compiled absolute counts separately from input features.

**Output.** JSON-serializable descriptors on demand. The compiler adapter reuses the extractor on the compiled result. The experiment stores selected metrics rather than a complete training dataset of all 17 features.

## 3. Independent equivalence verification

**Question.** Does the candidate implement the same operation for arbitrary inputs?

[unitary.py](../src/qprobe/verification/unitary.py) compares complete matrices. For n qubits each matrix has 2ⁿ rows, 2ⁿ columns and 4ⁿ entries. The worked example uses 16 × 16 matrices. Eight qubits require 256 × 256 matrices. This proof of concept stops at eight qubits.

The condition is U(candidate) ≈ exp(iφ) U(original) for one global φ. A global phase affects every amplitude equally. A relative phase can change interference. For example, I and Z both leave the probabilities of a computational-basis measurement unchanged when applied immediately before it. They act differently on a superposition. Comparing only measurement counts would miss the distinction.

1. Validate width, bound parameters and supported unitary gates. Barriers are allowed. Measurements, reset, control flow and other unsupported instructions yield an inconclusive check.
2. For a logical mutation, compare Operator(original) and Operator(candidate) in the same wire order.
3. For a compiled candidate, build Operator.from_circuit(compiled). It accounts for the recorded initial placement and final routing permutation. The logical reference is always the original benchmark.
4. Call Operator.equiv with absolute and relative tolerances of 1e-8. Only EQUIVALENT passes. NOT_EQUIVALENT and INCONCLUSIVE are both excluded from selection.

For example, a logical CX between q0 and q2 could be implemented on neighboring physical wires after initial placement. A raw comparison by wire number may report a difference. The layout tells the verifier where inputs entered and outputs ended. The worked example used identity placement and routing on the line. Across the archived study, 102 of 240 winners had a nonidentity routing permutation.

**Output.** A VerificationResult containing status, method, tolerances, elapsed time and any reason for failure. This is numerical evidence within tolerance. The project does not support additional ancilla wires, noise models or general dynamic-circuit equivalence.

## 4. Random mutation generation

**Question.** Where do alternative representations come from without reinforcement learning?

The [engine](../src/qprobe/mutations/engine.py) starts from a copy of the original on every draw. It shuffles the [three strategies](../src/qprobe/mutations/strategies.py) and uses the first applicable one. A separate step seed controls the chosen position, operands or ratio.

| Strategy | Selection | Preservation argument |
|---|---|---|
| Commutation | Adjacent commuting pair, prioritizing shared wires | AB = BA, with wire roles preserved |
| Identity insertion | Random boundary and valid wires for HH, XX or CX-CX | Each pair multiplies to identity |
| Rotation splitting | Bound RX, RY or RZ and a ratio between 0.2 and 0.8 | Same-axis angles add |

The engine verifies every step against the original, then rejects duplicate structures. The fingerprint includes ordered operations, operands, parameters and global phase. Unitary equivalence would remove all useful alternatives if used as the duplicate criterion.

### Worked edit

The original circuit is at zero-based manifest position 25. The mutation stream seed is 42 + 25 = 67. Draw 6 selected zero-based instruction 6, the seventh operation. It split a Y rotation on q3 using step seed 11989117946808637680.

```text
Before    RY(−3.097229938772436)
After     RY(−1.0373600581845994) → RY(−2.0598698805878364)
```

The first angle is about 33.49% of the original. Both rotations act on the same wire, so their product gives the original rotation. This changed its logical representation. The saved [original DAG](../results/supervisor_report/01_hardware_efficient_4q_2/original.svg) and [mutated DAG](../results/supervisor_report/01_hardware_efficient_4q_2/mutated.svg) show the edit.

The first six draws were accepted, so draw 6 became candidate 6. The original occupies slot 1, so candidate 6 was compiled in slot 7. Draw 8 was a duplicate. In general a generation draw number does not identify the compilation slot.

**Output.** For this circuit, 20 draws produced 19 unique verified alternatives. Across 30 circuits, 726 draws produced 570 accepted candidates and 156 duplicates. The accepted mix was 298 identity insertions, 151 commutations and 121 rotation splits. No learned policy influenced that distribution.

## 5. Compiler adapter

**Question.** What does Qiskit actually do to the original and alternative representations?

The [adapter](../src/qprobe/compilers/qiskit_adapter.py) passes each source to Qiskit with the same optimization level, target and other compiler options. Qiskit can translate gates into the target basis, optimize sequences, assign logical qubits to physical positions and route interactions. The precise pass sequence depends on its configuration and version.

| Setting | Study value | Reason |
|---|---|---|
| Optimization level | 3 | Apply the same preset in each arm |
| Basis | rz, sx, x, cx | Compare counts in one gate vocabulary |
| Topology | All-to-all or bidirectional line | Separate unrestricted connectivity from routing constraints |
| Physical width | Equal to logical width | Keep the comparison within the verifier's scope |
| Approximation degree | 1.0 | Request full-fidelity synthesis |
| Qubits initially zero | False | Preserve behavior on arbitrary input states |
| Processes | 1 | Control transpiler multiprocessing |
| Transpiler seed | 42 or its scheduled alternative | Isolate compiler randomness |

After compilation the adapter checks width, basis gates, physical connections and layout permutations. It extracts the structural metrics and calls the layout-aware verifier. The adapter records a failure reason if any step fails.

| Representation | Logical gates | Logical depth | Compiled gates | Compiled depth | Compiled CX |
|---|---:|---:|---:|---:|---:|
| Original | 33 | 12 | 60 | 21 | 9 |
| Split rotation | 34 | 13 | 60 | 20 | 9 |

These results occurred under both topologies at seed 42. The RY in the input is outside the chosen basis. Qiskit must express its action using supported operations. Output depth depends on the entire compiled dependency structure. The recorded scores do not identify which compiler pass caused the difference.

**Output.** A [CompilationResult](../src/qprobe/compilers/base.py) with the compiled circuit, settings, version, layout, metrics, verification and success status. Wall time spent transpiling is measured separately from verification and analysis.

## 6. Frozen benchmark generation

**Question.** Which inputs are used to test the idea fairly?

The [recipes](../src/qprobe/benchmarks/families.py) define five families. Each has two instances at 4, 6 and 8 qubits, giving 5 × 3 × 2 = 30 circuits.

| Family | Construction | What varies |
|---|---|---|
| Random Clifford | Six rounds of H/S/S†/X and paired CX | Discrete gates and random pairings |
| Rotation and entangling | Five rounds of RX/RY/RZ and paired CX/CZ | Continuous angles and interaction patterns |
| QFT | Hadamards and controlled phases, with or without final swaps | Structured long-range interactions and output order |
| QAOA-style | Initial H layer and two rounds of cycle RZZ and RX | Shared cost and mixer parameters |
| Hardware-efficient ansatz | Three rounds of RY, RZ and alternating nearest-neighbor CX | Independently sampled local rotations |

The QFT variants have different output order and are separate logical inputs. Neither is tested as an equivalent mutation of the other.

The recipe seed is 1000 × family index + 10 × width + instance. For family 5, width 4 and instance 2, the seed is 5042. In each of its three rounds the worked example receives four RY gates, four RZ gates and three CX gates. That gives 3 × 11 = 33 logical gates.

[dataset.py](../src/qprobe/benchmarks/dataset.py) saves QPY files, reloads them, checks structure and writes a [manifest](../benchmarks/main/benchmark_manifest.csv) with parameters, seeds, measurements and checksums. Existing different files are protected from replacement. Two hand-built diagnostics are stored separately and excluded from analysis.

**Output.** Thirty frozen inputs. A study reads these files rather than selecting circuits after looking at their scores. The eight winning examples in the supervisor report are a subset for explanation. Their success rate must be calculated against the full study.

## 7. Experiment orchestration and selection

**Question.** Is the observed gain associated with a different representation, an additional seed search or simply more attempts?

The [runner](../src/qprobe/experiments/runner.py) reads [poc.yaml](../configs/poc.yaml). It generates the pool once for each circuit and shares it across both topologies. Each topology has four independent sets of compiler calls.

| Arm | First call | Calls 2–20 | What the arm measures |
|---|---|---|---|
| A | Original, seed 42 | None | Configured single-call baseline |
| B | Original, seed 42 | Original, seeds 43–61 | Benefit of compiler seed exploration |
| C | Original, seed 42 | Mutations 1–19, seed 42 | Search over representations at a fixed seed |
| D | Original, seed 42 | Same mutations as C, seeds 43–61 | Changing representations on B's seed schedule |

### How a winner is selected

The [selection code](../src/qprobe/experiments/design.py) minimizes the ordered tuple **(two-qubit count, depth, total gates)**. Compare the first components. Compare depth only when the first components tie. Compare total gates only when both earlier components tie. Keep the earliest exact tie.

For the worked example on the linear topology, the recorded winners were identical in score to those on all-to-all.

| Arm | Winning slot | Transpiler seed | Score |
|---|---:|---:|---|
| A | 1 | 42 | (9, 21, 60) |
| B | 1 | 42 | (9, 21, 60) |
| C | 7 | 42 | (9, 20, 60) |
| D | 7 | 48 | (9, 20, 60) |

The same representation won C and D. The runner kept evaluating the remaining slots. Slot 7 is the first occurrence of the final best score, not a stopping rule. One layer saved out of 21 is a 4.76% depth reduction. The primary objective did not change.

For a contrasting example, on the linear topology `rotation_entangling_8q_1` changed from (66, 53, 192) to (64, 57, 197) under C. Saving two CX gates won even though depth grew by four and size grew by five. The objective encodes a design preference.

### Budget and evidence

- Full budget equals 30 × 2 × (1 + 20 + 20 + 20) = 3,660 compiler calls. The 570 mutated inputs were each compiled four times, once in C and D on each topology.
- A failed compiler call consumes a slot. A candidate rejected before compilation consumes generation effort. The draw limit is 500 per original. A shortage leaves a recorded incomplete budget.
- The [attempt log](../results/qprobe_poc_full_20261219T183747131324Z/attempts.csv) retains every score and failure. The [summary](../results/qprobe_poc_full_20261219T183747131324Z/summary.csv) has one row per circuit, topology and arm.
- The mutation history records edits and rejected draws. The compiler settings and environment identify the experiment. The runner saves original and winning QPYs with layout metadata. It does not save every losing compiled circuit.

**Output.** 240 selected results in the archived run, with no compiler failures or shortfalls. Changing the config creates a different experiment.

## 8. Paired result analysis and research reporting

**Question.** How often did each method win, by how much, and at what cost?

[analysis.py](../src/qprobe/reporting/analysis.py) matches outcomes by original circuit ID and topology. It checks candidate and seed pairing, verifies the recorded winner against the attempts, and flags incomplete groups. For a metric M, calculate the absolute reduction as reference M minus candidate M. Divide by the reference and multiply by 100 for a percentage. When the reference is zero, keep the absolute difference and leave the percentage undefined.

The **win rate** is the fraction of paired cases that improved the ordered score. It differs from the **percentage reduction** of a metric within one circuit. A 4.76% depth reduction on one input is a single win.

| Comparison | All-to-all W / T / L | Linear W / T / L | Question |
|---|---|---|---|
| B vs A | 0 / 30 / 0 | 12 / 18 / 0 | How much did seed search help? |
| C vs A | 4 / 26 / 0 | 4 / 26 / 0 | Can a changed representation help at seed 42? |
| C vs B | 4 / 26 / 0 | 2 / 17 / 11 | How did fixed-seed mutation search compare with seed search? |
| D vs B | 4 / 26 / 0 | 2 / 28 / 0 | Did mutations help under the same call count and seed schedule? |

**Interpretation.** C beat A in eight of 60 comparisons, involving five original circuits. C has a larger budget and includes A, which explains why a worse selected result is unlikely with repeatable baseline calls. D versus B is the cleaner matched-budget comparison. D won six times and tied 54 times. Five wins came from depth and one from total count. Neither method had a better two-qubit minimum at any budget slot in this run.

The archived wall time was 270.74 seconds. Generation, logical verification, transpilation and compiled verification were measured separately. C and D each include a full preparation charge in their standalone timing estimates. The actual run shared that work. Exact discovery timestamps were unavailable, so time-to-best is estimated by combining preparation time with the durations through the winning slot.

[report.py](../src/qprobe/reporting/report.py) produces tables and figures. [discoveries.py](../src/qprobe/reporting/discoveries.py) reconstructs selected mutations, recompiles them and checks their structures and layouts. The [research report](../results/qprobe_poc_full_20261219T183747131324Z/analysis/research_report.md) focuses on matched budgets. The [supervisor PDF](../results/supervisor_report/QProbe_supervisor_report.pdf) illustrates fixed-seed C versus A. The two reports answer different questions.

**Output.** Descriptive evidence for limited representation sensitivity. The primary hypothesis of fewer two-qubit gates beyond multi-seed Qiskit is unsupported in this run. The two topologies reuse the same originals, so pooling them does not create 60 independent circuits.

## Reproduce the worked example in one terminal

This shorter demonstration compiles A and C on the linear target. It loads one input, generates the full shared pool, checks that every output is eligible, and selects the winner using QProbe's own objective.

```bash
uv run --locked python - <<'PY'
from pathlib import Path
from qiskit import qpy
from qprobe.analysis import extract_features
from qprobe.compilers import CompilationConfig, QiskitCompilerAdapter, Topology
from qprobe.experiments.design import best_index
from qprobe.experiments.storage import fingerprint
from qprobe.mutations import MutationEngine

path = Path("benchmarks/main/hardware_efficient_4q_2.qpy")
with path.open("rb") as stream:
    original, = qpy.load(stream)

pool = MutationEngine().generate(
    original, seed=67, count=19, max_depth=1, max_attempts=500
)
sources = [original] + [item.candidate for item in pool]
compiler = QiskitCompilerAdapter(
    CompilationConfig(seed_transpiler=42, topology=Topology.LINEAR)
)
results = []
for i, source in enumerate(sources):
    result = compiler.compile(
        original, input_id=fingerprint(source),
        candidate=source if i else None,
    )
    results.append(result)
    if not result.success:
        print("Failed slot", i+1, result.failure_reason)

winner = best_index(results)
if winner is None or not results[0].success:
    raise RuntimeError("No verified baseline comparison available")
print("Candidates", len(pool), "winning slot", winner+1)
for i in [0, winner]:
    before = extract_features(sources[i])
    after = results[i].metrics
    print("Logical gates and depth", before.total_gate_count, before.circuit_depth)
    print("Compiled score", after.two_qubit_gate_count, after.circuit_depth,
          after.total_gate_count)
if winner:
    print("Winning edit", pool[winner-1].history[0])
PY
```

The original occupies index 0 of the results. The mutation list starts at index 0 for candidate 1, hence the subtraction when retrieving the winning history. The study itself ran A separately from C's original slot.

## Verification and the future role of learning

The [engineering audit](audit_report.md) independently checked all 570 accepted logical edits, 240 winners and five archived discoveries. It also documented limits on portability and the absence of archived compiled losers. This is quality assurance across the pipeline.

A future learned policy could choose among the existing edit types, sites and parameters using circuit observations. It would still need the independent verifier, controlled compiler and matched evaluation. Today the scores select winners and support analysis. They do not update future mutation choices. The existing cohort has already informed design decisions, which matters when planning a fresh held-out evaluation.
