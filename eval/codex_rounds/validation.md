# Checking the third-round result

The third run cleared the original goal on the six known requests. Both arms delivered 18 of 18. The first revision and new conversation both took less time in five of the six cases. One multi-size request required a retry. Reported uncached input was higher on five tasks, particularly quick trimming and compression. The three-turn result alone cannot establish that the editor reliably improves a new request.

Before the next run, retain all six tasks, equal weighting, the [original decision rule](protocol.md) and all costs, including any failed tool call or manual repair. Reverse which arm goes first on every task. Make these checks before looking at new requests.

- Does the change of order reproduce at least 20% lower median paired elapsed time and output tokens, more than three faster cases and at least five spontaneous first-turn uses without losing deliveries? Check the same threshold on complete pairs. Report all runs even when they miss.
- For exact times or a byte limit, does the short command reach an actual delivery? Report which interface the agent used. Check uncached input independently from total input, and include original clip and audio timing. An improved CLI that the agent ignores has no demonstrated end-to-end benefit.
- Verify that a title still follows the right shot, an annotated chart remains visible on a phone, a genuine pause after speech does not incur an extra repair and the edited files still reopen from the original tracks. Watch for a reduction in quality checks or a change in accepted outputs.
- Retest the **same wheel** on the [four new requests](holdout.md) and five freshly initialized pairs of the field task. Alternate order on the latter, starting with Codex alone. Field was chosen after the first round because it exposed the lost chart. Report every result, distributions, time and output savings separately. Keep the new requests locked until choosing the candidate.

If a regression requires another change, retain the measurements and identify the failed condition before starting a new edition. The first test on each new prompt remains the transfer result even if the product is subsequently repaired.
