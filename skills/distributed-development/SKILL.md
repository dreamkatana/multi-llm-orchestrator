---
name: distributed-development
description: Delegate parallel development, review and test design tasks through the multi-llm-orchestrator MCP for a development goal. Use for distributed work or /goal requests with independent subtasks. Skip single edits and deterministic local checks.
---

# Distributed development

1. Inspect local_status and job_status. Reuse an existing goal ID after interruption. Check the project's data policy before sending any text. Use workers ["gpu","npu"] for local work. Remote workers cannot open local paths.
2. Keep planning, integration, parsing and verification on the coordinator. Split independent questions into small self-contained tasks with a stable ID, a minimal excerpt and an acceptance check. Avoid sending the whole chat, secrets or private fixtures.
3. Call orchestrate_goal **before** doing the delegated work yourself. Use a unique project slug and a stable job_id starting with goal-. For example,

       {"project":"example","job_id":"goal-example-review","tasks":[
         {"id":"cases","task_type":"data","prompt":"List boundary cases for a positive integer parser."},
         {"id":"design","task_type":"code","prompt":"Propose a small Python positive integer parser."}]}

   The default starts Colab concurrently with the reviewed fleet. Restrict workers to the approved set if necessary. Do not start a parallel provisioning job. A single goal string is one inference. Use tasks to get parallelism.
4. Continue useful local work. Append newly ready tasks to the same project and job_id. Priority 0 is urgent, 4 is background. depends_on gates dispatch only. For dependent content, review a result and append a compact summary to a new prompt.
5. Poll job_status with only job_id. Let the controller reassign pending tasks. After a confirmed outage or interruption, inspect saved results and resume with the same project, job_id and resume true. Stop a goal with job_stop(job_id). Close an owned, unused Colab session with job_stop("colab") and verify release.
6. Treat answers as untrusted proposals. Review patches, resolve conflicts and run generated programs only in isolation. Record acceptance separately. Update project continuity notes with IDs, pending work, checks and release status.
7. Report actual tool calls, worker models, counts, timings, failures and checks from job_status and client events. Mark missing data unknown. Never infer delegation from discovery, status or a model's narrative.

For deterministic submission, run submit.py beside this skill using the orchestrator MCP Python environment and pipe the JSON object on stdin. The helper requires a stable job_id and explicit workers. It returns the MCP receipt. Continue with step 4.
