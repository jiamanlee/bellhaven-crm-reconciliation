# Bellhaven | CRM Ownership Reconciliation

A Python-based CRM reconciliation tool that identifies facility ownership discrepancies, presents matching evidence for human review, and applies approved changes through the CRM API.

## 1. Overview

- Extracts facility information from the operator's website and retrieves all CRM accounts.
- Identifies missing accounts, ownership changes, duplicates, and data discrepancies.
- Provides a review interface with matching evidence and proposed changes.
- Executes only approved CRM updates and maintains a persistent decision log.
- Supports scheduled refreshes and safe reruns.

**Validation Results:** 35 website facilities identified, 22 CRM changes verified, zero pending proposals after refresh, and all 9 automated tests passed.

## 2. Quick Start

**Requirements:** Python 3.9+

On macOS, run:

```bash
bash Start.command
```

Alternatively, set up the environment manually:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python review.py serve
```

On Windows, activate the environment using `.venv\Scripts\activate`.

Enter the sandbox API token when prompted and open http://127.0.0.1:8765.

Keep the local `private/` directory across runs to preserve review history. Credentials and runtime data are excluded from source control.

## 3. Matching Logic

Facility identity and ownership are evaluated separately using normalized fields and weighted matching.

| Matching Field | Weight |
|---|---:|
| Street address | 45% |
| Facility name | 20% |
| Phone number | 15% |
| ZIP code | 10% |
| City | 5% |
| State | 5% |

Scores rank candidate evidence rather than represent probabilities. Geographic validation prevents false matches across markets, while ambiguous candidates are flagged for human review.

The system classifies discrepancies into Create, Update, Reparent, CHOW, Duplicate, Unlisted, and Ambiguous.

## 4. Review and Data Integrity

The reviewer compares website and CRM evidence before approving or rejecting each proposal.

- **Ownership changes:** Reparent directly when either lifetime revenue or outstanding AR is zero. When both are positive, create a new account and link the original through `chow_current_account`, preserving its financial history.
- **Duplicates:** Retain the better-supported account, inactivate the duplicate, and populate `duplicate_of_account`. No accounts are merged or deleted.
- **Unlisted facilities:** Flag as Needs Review rather than assume an ownership change.
- **Ambiguous records:** Require further investigation before changing ownership.

The application revalidates proposals before writing, verifies CRM changes afterward, and stores decisions in SQLite to prevent repeated proposals. Interrupted writes require verification before retrying.

## 5. Scheduling and Testing

The included `daily.cron` provides an example schedule for daily reconciliation at 6:15 AM. Configure the deployment path and `CRM_TOKEN` securely before enabling it.

Manual refresh:

```bash
python review.py sync
```

Run automated tests:

```bash
python -m unittest -v
```

The nine tests cover ownership changes, duplicate handling, geographic conflicts, missing balances, interrupted API responses, stale proposals, rejection persistence, and web functionality.

Scheduled refreshes generate proposals only; CRM changes require individual approval.

## 6. Project Structure

| File | Purpose |
|---|---|
| `sources.py` | Website scraping and CRM integration |
| `matching.py` | Entity matching and classification |
| `review.py` | Review workflow, persistence, and CRM updates |
| `templates/index.html` | Review interface |
| `test_review.py` | Automated tests |
| `daily.cron` | Daily scheduling configuration |
| `requirements.txt` | Python dependencies |
| `Start.command` | macOS startup script |

## 7. AI Usage and Next Steps

ChatGPT and Codex assisted with implementation, debugging, and test development. I reviewed the matching evidence, evaluated business rules, completed the CRM approvals, and validated the reconciliation results.

Future improvements include:

- Calibrating matching weights against labeled examples.
- Introducing AI-assisted recommendations for ambiguous matches while retaining human approval.
- Improving review navigation through persistent scroll position and automatic advancement.
- Adding ownership history, server-side idempotency keys where supported, and multi-user concurrency controls.

The current implementation is designed for a single reviewer and CRM workspace.
