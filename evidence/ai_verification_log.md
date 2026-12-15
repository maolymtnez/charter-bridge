# AI verification log: Charter Bridge

This log records what AI produced, what I (Maoly Martinez) checked, and what was corrected. All data is fictional unless a public source is named.

| # | Date | What AI produced | What I checked | Problem found | Correction |
|---|---|---|---|---|---|
| 1 | Dec 2026 | Excel tool comparing last month's and this month's Sapphire enrollment exports (built with Claude) | Tested it against real exports and compared it with my own conditional-formatting checks | The tool reported students as "not on this month's list" when they were. **I caught this.** | The cause was a 600-row capacity limit, while real exports have about 700–800 rows. Capacity was raised to 1,200 rows and the results were rechecked. |
| 2 | Dec 14, 2026 | Speaker notes for slides 14–15 (AI-drafted) | Compared the notes with the actual embedded video file | The notes said the commercial was "silent", but the embedded MP4 has the song. | The notes were rewritten to describe the video correctly. |
| 3 | Dec 14, 2026 | Risk slide text: "Rate logic and proration must be tested" | Compared it with my school's billing practice | Our billing does not prorate (a full month or nothing). | Changed to "Rate logic and billing rules must be tested." The reconciliation code uses the no-proration rule, and a test covers it. |
| 4 | Dec 14, 2026 | First live run of the multi-agent system (GitHub Actions run #1, log `agent_run_20261215_032722.jsonl`) | Reviewed the run log and report line by line | All four agents hit the output limit (`stop_reason: max_tokens`). The Market and Competitor answers were cut off mid-sentence, and the Financial and Reviewer agents returned **no text**, even though the workflow showed a green check. The "sources" lists also mixed sources actually cited with every search result seen. | Raised the output limit from 1,800 to 8,000 tokens. Added a log warning whenever an answer is cut off. Separated "cited" sources from "searched" sources. Added a test. Then re-ran the agents. |
| 5 | Dec 14, 2026 | Live charter-school counts | Compared the free API result with the deck | NCES CCD 2023 (via the Urban Institute API) lists **183** Pennsylvania charter schools, and a Commonwealth Foundation fact sheet (April 2026) cited by the Market agent reports **176** charter schools, 14 of them cyber. The deck uses **164 + 14 = 178** (2024–25 counts). | No change to the deck's model, because the counts come from different years and sources. Noted as an item to verify against the PA Department of Education list. |

## How each figure was checked
- **Reconciliation totals** (expected $16,890.00, invoiced $14,367.00, paid $12,787.00): recalculated by hand from the CSV files, and enforced by automated tests.
- **Financial model** (Year 1 −$11,700; Year 2 −$2,465; Year 3 $9,387.50; Year 3 ending cash $15,222.50; TAM $2,074,000; SAM $656,000; SOM $48,000): recalculated in Python by the Financial Analysis Agent, matched to the Excel workbook, and enforced by automated tests.
- **Agent research claims:** treated as unverified until the cited source is opened and read.
