---
license: other
license_name: upstream-terms-preserved
license_link: LICENSE.md
task_categories:
- tabular-classification
configs:
- config_name: default
  data_files:
  - split: train
    path: extract/public/train.csv
  - split: validation
    path: extract/public/eval.csv
  - split: test
    path: extract/private/holdout.csv
---

<!-- dataset-factory:links -->
**Dataset Factory · v-6c4bc1d6697f6334**

[Dataset website](https://earino.github.io/factory-epa-icis-civil-penalty/versions/v-6c4bc1d6697f6334/) · [GitHub release](https://github.com/earino/factory-epa-icis-civil-penalty/releases/tag/v-6c4bc1d6697f6334) · [Hugging Face](https://huggingface.co/datasets/earino/factory-epa-icis-civil-penalty/tree/v-6c4bc1d6697f6334) · [Catalogue](https://earino.github.io/dataset-factory-site/)

Artifact: 4caacf5206f0c5a2e32ab5d4cf7463b447f4b3474e8efb3549e08a2b418ca970
<!-- /dataset-factory:links -->

# Will an EPA civil enforcement case yield a federal penalty of at least $100,000? Forward prediction from ICIS case-initiation records

At the moment EPA files a federal civil enforcement case (or issues a formal administrative order), will the case conclude with total federal penalties of at least $100,000?

Derived from U.S. Environmental Protection Agency (EPA), Enforcement and Compliance History Online (ECHO). This is not its official product.

Prediction time: The case-initiating milestone ACTUAL_DATE: Complaint Filed With Court for judicial cases or Complaint/Proposed Order for administrative cases, before settlement or penalty amounts are recorded.

Evaluation scope: `retrospective_research`. Public validation is development data. The downloadable labeled holdout is public; it is not cryptographically sealed. No final holdout benchmark score is claimed.

## Measured baseline

The existing runner was used unchanged on public validation. See `evaluation.json` for rows, controls, per-year results and limitations.

```json
{
  "full_model": {
    "auc": 0.8060233673807501,
    "brier": 0.06613106212781962
  },
  "majority_prior": {
    "auc": 0.5,
    "brier": 0.08217320004459863
  },
  "calendar_identity": {
    "auc": 0.4661860890611268,
    "brier": 0.08233798998290413
  }
}
```

## Limitations

- Current-vintage snapshot: ECHO is refreshed weekly and the download is not a historical freeze. Filing-time availability is reconstructed from case-initiating fields; later amendments and data entry may be reflected.
- Only cases with a recorded final order/conclusion by 2025-12-31 are included. Pending, withdrawn, combined, or unreported cases are excluded, so the task conditions on eventual conclusion and may overstate penalty incidence.
- One case per primary facility: repeat cases at the same facility are dropped, which limits inference about repeat offenders and reduces sample size.
- EPA-led cases only (LEAD='E'); state-led NPDES formal actions (LEAD='S') are excluded, so results do not generalize to state enforcement.
- Federal penalties only: state and local penalties, SEPs, compliance-action costs, and cost recovery are excluded from the label and features.
- Penalties are nominal USD, not inflation-adjusted; the $100,000 threshold is fixed across the 2005-2019 cohort.
- n_facilities, n_defendants, and n_violation_types are as recorded in the current case file and may include later amendments; they are not guaranteed to be frozen at filing.
- Multi-facility and multi-defendant cases complicate facility-level deduplication; assigning a case to its first REGISTRY_ID may drop related facility links.
- Penalty outcomes reflect settlement negotiations and case-specific legal strategy, not only violation severity; no causal interpretation is warranted.
- Defendant names, case names, street addresses, and ZIPs are excluded from the modeling table to avoid personal data; only aggregate counts and coarse location and industry are used.
- Pre-2000 data quality is not assessed by EPA and is avoided; the cohort starts in 2005.
- Current-vintage ECHO snapshot: the download is refreshed and is not a historical freeze; filing-time availability is reconstructed from case-initiating fields and later amendments may be reflected.
- Only cases with a recorded final order or conclusion by 2025-12-31 are included; pending, withdrawn, combined, or unreported cases are excluded, so the task conditions on eventual conclusion and may overstate penalty incidence.
- One case per primary facility drops repeat cases at the same facility and reduces sample size.
- EPA-led cases only; state-led NPDES formal actions are excluded, so results do not generalize to state enforcement.
- Federal penalties only; state and local penalties, SEPs, compliance-action costs, and cost recovery are excluded from label and features.
- Penalties are nominal USD, not inflation-adjusted; the USD 100000 threshold is fixed across the cohort.
- Facility, defendant, and violation counts are as recorded in the current case file and may include later amendments; they are not guaranteed frozen at filing.
- Multi-facility and multi-defendant cases complicate facility deduplication; assigning a case to its primary facility may drop related facility links.
- Exact source column names for some files were not independently confirmed in this write-only phase; the builder resolves documented aliases and aborts with archive member, observed headers, and missing names if a required field is absent.
- No uncertainty interval; observed differences do not establish universal headroom

## Loading and reproduction

Verify all downloaded files with `verify_dataset.py`. CSV splits live under `extract/`; `meta.json` declares the target and identifiers. `MANIFEST.json` binds data, source snapshot, code and measured evidence.

To reconstruct without network source drift, extract `source-snapshot.tar.gz` into a new cache directory, install `reproduction/requirements.txt` in an isolated Python environment, then run `python reproduction/dataset_run.py --output NEW_EMPTY_DIRECTORY --source-cache CACHE_DIRECTORY`. Compare the qualification artifact digest with this manifest. This performs full validation and baseline evaluation and may need worker resources.

See `LICENSE.md` for source terms and preserved attribution.
