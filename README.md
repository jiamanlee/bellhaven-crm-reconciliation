# Bellhaven | CRM ownership review

This local Python app compares the operator's current portfolio with a single CRM workspace. A scheduled refresh can produce proposals. Only an individual approval in the review screen can initiate a CRM change.

## Run locally

Use Python 3.9+ in the extracted project directory. On macOS, run `bash Start.command` to create a local environment if needed and launch the app.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest -v
python review.py serve
```

On Windows activate with .venv\Scripts\activate. On first launch, paste only the sandbox token into the hidden terminal prompt. The first scrape takes a little time. The browser opens at http://127.0.0.1:8765. On subsequent launches use Connect CRM to refresh account evidence. Refresh both sources also re-scrapes the website. Stop with Ctrl+C. Run only one local server per workspace. The private directory is local state, so keep it across runs, use separate installations for different workspaces and exclude it from source control.

## Review

Select a proposal and compare the source link, billing address, care, phone, account ID, parent and balances. Expand candidate evidence for alternatives. Reject records a local decision. Approve sends only the proposed fields, then checks the CRM inventory for the result. For CHOW it also completes the approved link. Check the decision log and the read-only CRM browser. Re-run the refresh after review. A rejected proposal can remain visible in the full reconciliation without returning to the pending queue.

## How it works

- **sources.py** combines homepage features with all directory pages, validates both published counts, and reads detail pages including all care offerings. The initial run found 34 directory locations plus one homepage-only community. It paginates all CRM accounts without a brand filter, validating total count and unique IDs.
- **matching.py** compares normalized fields across facilities, excluding parent rows, previous CHOW accounts and linked duplicates. Exact street contributes 45, name similarity up to 20, phone 15, ZIP 10, city 5 and state 5. Missing values earn zero. Scores rank evidence and are not probabilities. State must agree, along with local address evidence or phone. A phone-only lead also needs name, city and ZIP corroboration for a direct fix. Exact phone is useful for ties but can change after acquisition. A PO box may be a valid billing address.
- **Identity and ownership**. Separate names at a shared address can represent different operators. Prefer an exact Bellhaven account when supported. Where unresolved, propose a review flag without changing ownership. For same-owner duplicates require matching name, address and care, a unique phone advantage and no billing exposure on the losing copy. Inactivate it and set duplicate_of_account. No merge or deletion. Absence from both sources prompts Needs Review and a note, retaining the parent until ownership can be confirmed. Create only when no candidate passes the geographic gate. For new accounts map Memory Support to Memory Care and Short-Term Rehabilitation & Nursing to Skilled Nursing. Use the first offering for the single care field and retain all in the note.
- **review.py** checks all CRM pages immediately before approval and recomputes the proposal. A changed proposal stops the write. Positive lifetime revenue AND positive outstanding AR trigger CHOW. Create a new Bellhaven account, verify its identity, and patch only chow_current_account on the old account. If either balance is zero, reparent directly. Missing or invalid balances require review. The app checks the resulting fields after writes. It assumes the API accepts flat JSON fields and returns them in the paginated list.
- **Persistence**. SQLite stores the snapshot and one decision per action, account ID, source URL and proposed payload. A changed correction may generate a new proposal. Keep the database. An interrupted approval remains in Checking. Verify / finish can locate an already-created record and complete the approved CHOW link. It never automatically repeats an uncertain POST. If the result is missing or ambiguous, stop and reconcile manually with the CRM before resetting the affected log entry. There is no distributed transaction across SQLite and the CRM. Use a single reviewer and avoid concurrent edits.
- **Daily run**. daily.cron is an example, not installed. Adjust paths, create private/ first and supply CRM_TOKEN through the scheduler environment. Run python review.py sync to refresh the local snapshot and count pending decisions. A failed scrape leaves the previous snapshot intact. The scheduled job has no approval path.
- **Tests**. test_review.py uses synthetic accounts and a fake CRM. It covers billing branches, recovery, stale decisions, duplicate handling, state conflicts, rejection persistence and HTTP form protection. No real credentials are required.

## Short writeup

I treated facility identity and parent ownership as separate decisions. I combined the directory and homepage to capture locations missing from the directory, then compared each site against all facility accounts, including those with unrelated names. Street address carries the most weight. I used phone and name as supporting evidence, with a state check to avoid same-name matches across markets. I kept alternate candidates visible because a shared address alone cannot establish ownership.

The reviewer sees the proposed fields and billing exposure before approving. I preserve the original account when both revenue history and open AR exist, link it to the new account, and retain a decision log for daily reruns. For duplicates I keep the better-supported record. I flag unlisted sites for investigation because website absence alone does not prove a sale.

I used ChatGPT and Codex to draft the scraper, matching logic, review interface and tests. I checked the data profile, questioned the reliability of individual fields and used a simulated review run to check replay behavior. Next I would validate the weights against labeled decisions, add ownership history and use server-side idempotency keys if supported.
