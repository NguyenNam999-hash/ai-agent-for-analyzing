# Node Flow (LangGraph v2)

Source: `backend/app/analytics_agent/graph/builder.py`, `routing.py`, `guardrails/graph.py`.

## Flow diagram

```mermaid
flowchart TD
    START([START]) --> IG[input_guard]
    IG -->|"error_code set"| FAIL[fail]
    IG -->|"policy_flags: write/exfil/PII/app_user/off_topic"| PR[policy_refusal]
    IG -->|"valid plan"| DA[data_analyst]
    PR -->|"ok"| RN[renderer]
    PR -->|"error"| FAIL
    DA -->|"empty analysis (tool loop)"| DA
    DA -->|"analysis present"| EG[evidence_gate]
    DA -->|"error"| FAIL
    EG -->|"missing goal evidence"| DA
    EG -->|"evidence ok / unavailable_reasons"| INS[insight_generator]
    EG -->|"error"| FAIL
    INS -->|"empty insights"| INS
    INS -->|"needs_more_evidence & followup <= max_followups"| DA
    INS -->|"needs_more_evidence & over max_followups"| FAIL
    INS -->|"ok"| RG[report_generator]
    INS -->|"error"| FAIL
    RG -->|"empty draft_report"| RG
    RG -->|"draft present"| QC[quality_checker]
    RG -->|"error"| FAIL
    QC -->|"empty review"| QC
    QC -->|"verdict=pass"| VAL[deterministic_validator]
    QC -->|"revise/block & repair_count <= max_repairs"| ROUTE{issue.suggested_route}
    QC -->|"revise/block & over max_repairs"| FAIL
    QC -->|"unknown verdict"| FAIL
    ROUTE -->|"report_generator"| RG
    ROUTE -->|"insight_generator"| INS
    ROUTE -->|"data_analyst"| DA
    VAL -->|"approved & draft present"| RN
    VAL -->|"violations & repair_count <= max_repairs"| REPAIR{repair_route_for_violations}
    VAL -->|"over max_repairs"| FAIL
    VAL -->|"no violations, no draft"| RG
    REPAIR -->|"INSIGHT_*"| INS
    REPAIR -->|"REPORT_EVIDENCE_INVALID / GUARDRAIL_EVIDENCE_INVALID"| DA
    REPAIR -->|"other"| RG
    VAL -->|"error"| FAIL
    RN -->|"ok"| FIN[finalize]
    RN -->|"error"| FAIL
    FIN --> END([END])
    FAIL --> END
```

## Nodes

| Node | Role | Outgoing routes |
|---|---|---|
| `input_guard` | Gate policy flags and input errors | `data_analyst` / `policy_refusal` / `fail` |
| `policy_refusal` | Emit refusal response | `renderer` / `fail` |
| `data_analyst` | Call tools, produce evidence | `evidence_gate` / `data_analyst` / `fail` |
| `evidence_gate` | Check goal evidence coverage | `insight_generator` / `data_analyst` / `fail` |
| `insight_generator` | Build insights from evidence | `report_generator` / `data_analyst` / self / `fail` |
| `report_generator` | Build draft report | `quality_checker` / self / `fail` |
| `quality_checker` | Review report quality | `deterministic_validator` / repair route / `fail` |
| `deterministic_validator` | Grounding and policy check | `renderer` / repair route / `fail` |
| `renderer` | Deterministic markdown render | `finalize` / `fail` |
| `finalize` | Close run state | `END` |
| `fail` | Terminate with error | `END` |

## Hard constraints

- Every conditional edge is checked against `ROUTE_ALLOWLIST` in `guardrails/graph.py`. Targets outside the allowlist are filtered out of the graph.
- Repair budget: `max_repairs=3`. Follow-up budget: `max_followups=2`. Over budget routes to `fail`.
- Default recursion limit: `DEFAULT_RECURSION_LIMIT = 60`.
- `insight_guard` is in `ROUTE_ALLOWLIST` but is not added as a node in `builder.py`. No router points to it today.
- Only `data_analyst` calls tools. `quality_checker` and `deterministic_validator` only gate and route; they never override deterministic policy.
