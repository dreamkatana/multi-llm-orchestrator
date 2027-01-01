# Validation report

The local, simulated and live measurements below use distinct workloads. Each row describes the workload being compared. The [v2 metrics page](https://dreamkatana.github.io/multi-llm-orchestrator/metrics.html) publishes reviewed aggregate data.

| Workload | Execution | Accepted | Timing |
|---|---|---:|---|
| Local JSON matrix | Radeon 860M · Qwen3.5 9B | 360/360 | q30 median 48.31 s |
| Local JSON matrix | XDNA 2 · Qwen3.5 4B FLM | 299/360 | q30 median 39.72 s |
| Local JSON matrix | GPU + NPU | 360/360 | q30 median 34.49 s |
| Capacity screen | Colab T4 · Qwen3 14B | 4/5 | 435.92 s including setup, 17.77 warm tok/s |
| Capacity screen | Kaggle 2×T4 · Qwen3.6 35B | 4/5 | 559.15 s worker elapsed, 68.87 warm tok/s, excluding queue wait |
| Hybrid q30 | Seven local and cloud workers | 27/30 | 22 gateway tasks in 12.0 s. Cloud timings measured separately |
| Reviewed fleet q3 | GPU, NPU and Groq | 3/3 | Last answer in 2.83 s |
| Gateway probes | NVIDIA Ultra and Bilibili | 1/1 each | 0.825 s for JSON and 1.376 s for translation |

The local NPU misses in the controlled matrix were arithmetic. The capacity screen required three exact JSON matches, a scheduling response and an isolated HTTP check. Both cloud models passed the JSON and API cases and missed scheduling. The hybrid q30 run received all 30 responses. Both cloud partitions returned four exact matches each. The 22 gateway tasks accounted for the other 19 exact matches. The [historical v1 dashboard](https://dreamkatana.github.io/multi-llm-orchestrator/v1.html) covers a separate workload.

## Practical documentation review

The same public README and response rubric were submitted to Colab and Kaggle. Each worker was asked for the offline test command, first inference command, status command, resume command, cloud approval requirement and missing prerequisites. The ground truth was compared against the repository commands. The review did not execute model output. Raw answers and provider IDs remain private.

| Worker and version | Correct operational fields | Input/output tokens | Request | End to end |
|---|---:|---:|---:|---:|
| Colab T4 · Qwen3 14B · initial README | 1/5 exact | 852/155 | 94.33 s | 401.76 s through release |
| AMD NPU · Qwen3.5 4B FLM · initial README | 3/5 exact | 864/237 | 11.39 s |  |
| AMD NPU · Qwen3.5 4B FLM · revised README | 5/5 exact | 919/193 | 9.27 s | 20.7 s for the two sequential NPU requests |

The five exact fields were the offline test command, first inference command, status command, resume command and cloud approval. Prerequisite remarks were reviewed qualitatively. The Colab model selected the wrong offline command, omitted the worker prefix twice and answered that cloud approval was unnecessary. The same-model NPU comparison improved from three exact fields to five after the revision. The final README also includes a Python version check and an explicit local GPU endpoint check. This was a small onboarding check with one generation per version and device.

The Kaggle notebook was still queued when the local collector was stopped at the operator's request. The installed CLI offers no cancel operation. This check has no Kaggle score. The earlier completed Kaggle capacity and hybrid measurements remain in the table above.

## Release verification

The full optional-dependency suite passed 84 tests after moving them to `tests/` (9.27 s). The README command walkthrough in an isolated loopback fixture returned 3/3 responses, displayed zero pending tasks, and sent zero extra inference requests on resume. The historical dashboard remains byte-for-byte identical. GitHub Actions passed before promoting the release to main. Chromium verified the published landing page and navigation to the benchmark report at 390 px and 1440 px.

Costs and quota choices are manual. The report uses reported timings and token counts where present. It does not estimate savings or extrapolate from single requests. Start real work with a small manifest, preserve accepted outputs and evaluate larger batches using task-specific checks.

## Kilo Code

The extension CLI connected to the workspace MCP. Direct MCP checks identified both configured models and returned correct results on two separate tasks, one per device. With the GPU as the Code mode coordinator, the 4096-token context overflowed three times before any tool call. Check the actual tool events when testing a coordinator. A summary of planned work does not establish delegation.

An isolated Kilo extension CLI run in Code mode used OmniRoute `free-coding` with only the two project MCP tools allowed. In 9.05 seconds it called status once and inference twice. The GPU returned 27 for 13 + 14 and the NPU returned HELLO for an uppercase request. No tasks remained pending. Four coordinator steps reported 12,849 tokens in total, including repeated context. A subsequent multi-step Kilo Code chat coordinated an email validator on the GPU (`qwen3.5-9b`, 4.881 s, 68/60 tokens) and five test cases on the NPU (`qwen3.5-4b-FLM`, 6.749 s, 83/144 tokens), reconciling a TLD edge-case mismatch between the two isolated workers. After expanding `ide_mcp.py` (85 offline tests passing), a live graphical Kilo Code session verified `fleet_infer` across local GPU (`local-gpu/qwen3.5-9b`, 33.73 s, 65/418 tokens) and NVIDIA (`nemotron-3-ultra-550b-a55b`, 1.59 s, 83/277 tokens) with full MCP-reported telemetry, alongside non-submitting `hybrid_infer` (`submit=False`) and `job_status` inspection.

## Distributed goal screen

An isolated Kilo CLI run with OmniRoute free-coding explicitly requested a four-task MCP submission. Client events recorded one completed orchestrate_goal, one invalid status request and one successful status request. Four coordinator steps reported 13,172 tokens including cache reads. This confirms explicit delegation. It does not measure spontaneous delegation by /goal.

| Worker | Model | Input / output tokens | Request seconds |
|---|---|---:|---:|
| GPU | Qwen3.5 9B | 15 / 2 | 1.363 |
| NPU | Qwen3.5 4B FLM | 11 / 2 | 0.648 |
| NVIDIA | Nemotron 3 Ultra 550B A55B | 20 / 17 | 0.624 |
| Groq | GPT-OSS 120B | 74 / 48 | 0.747 |

All four synthetic color responses matched their individual expected strings. Each worker completed 25%. Groq took one task preferred by NVIDIA. Peak overlapping request count was four and the time-weighted mean was 2.49. The worker total was 120 input and 69 output tokens. This small screen cannot establish long-run shares or token savings on development projects.

A separate Tesla T4 screen loaded Qwen3 14B in 323.426 seconds including provisioning. Two consecutive requests on the same VM matched their expected strings in 87.713 and 1.925 seconds respectively. Each reported 19 input and two output tokens. The final session check found zero sessions and zero active assignments. Late Colab admission to a concurrent goal was tested with simulated endpoints only.

The offline selection covers priority, duplicate IDs, dependency cycles, late arrivals, interrupted attempts, cooldown, total outage, empty answers, background dispatch, simulated accelerator refusal, session renewal and shutdown. It excludes Kaggle tests. Coordinator totals can be attached using the [event import](guides/operations.md#distributed-development).
