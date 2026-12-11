# Local filing evidence selector

`northline.evidence_model.select_evidence(teachings, facts)` ranks supplied filing descriptions by their similarity to each supplied teaching summary. A selected ID gives the reader a filing observation to inspect. Source verification, filing dates, financial amounts and eligibility decisions belong to the calling pipeline.

## Inputs and results

| Input | Contract |
| --- | --- |
| Teachings | A dictionary containing any subset of `P020`, `P030` and `P048`. The filing pipeline supplies only P030 and P048. P020 requires an independent fund-holdings disclosure. Each summary must be verified by the cutoff. |
| Facts | A dictionary of up to 16 distinct opaque IDs in the range `F1` through `F99`. Values are caller-prepared English descriptions of observation types. Keep issuer identity, ticker, amounts, URLs and raw provider data in the evidence packet. |
| Text and request size | Each value is nonblank text up to 1,024 UTF-8 bytes, using printable characters and whitespace. The serialized request has an 8,192-byte limit. |
| Selection | A dictionary keyed by supplied teaching IDs. Each value contains one or two distinct supplied fact IDs, in relevance order. A fact can be relevant to multiple teachings. Omitted teachings represent abstentions. Empty input maps or complete abstention produce `{}`. |
| Failure | Invalid input, unavailable local assets or executables, timeout, a failed helper or any malformed response produces `None`. The caller can render its deterministic brief on either abstention or failure. |

## Inference and limits

The selector uses Apple’s 512-dimensional English sentence embedding, revision 1. The system JavaScript for Automation interpreter loads it through Natural Language. A fresh helper embeds each summary and fact description once, normalizes its vector, then scores each pair by cosine similarity. [Apple’s Natural Language embedding API](https://developer.apple.com/documentation/naturallanguage/nlembedding)

Two retrieval settings control how many reading pointers appear. A score must reach 0.25 and fall within 0.04 of the best supplied fact for that teaching. The selector returns up to two qualifying IDs, breaking exact ties by numeric fact ID. These are implementation choices for text retrieval. They carry zero weight in any investment decision. The caller resolves IDs against its dated packet and applies its own evidence checks.

The identifier `MODEL_ID = "apple-nl-sentence-en-r1-selector-v1"` covers the requested model revision and selection settings. Change the selector version when changing these settings or the inference algorithm. The helper runs once under a macOS sandbox that denies network access and process forks. The four-second deadline (`MAX_SECONDS`) includes process startup. The parent caps the response at 512 bytes, checks the exit status and validates the complete JSON object, including duplicate keys and duplicate IDs. Unsupported hosts return `None`. Inference uses the installed OS asset and requires no model download, account or API credentials.

## Observed on the project Mac

On December 11, 2026, the English revision 1 model on macOS 26.7.3 arm64 processed the two production teaching summaries and these exact packet descriptions in 0.10 seconds.

| Supplied ID | Exact description |
| --- | --- |
| F1 | Reported annual net income or loss. |
| F2 | Reported annual net cash provided by or used in operating activities. |

| Teaching | Model response | References retained by the filing pipeline |
| --- | --- | --- |
| P030, company screening | F1 | F1, the reported earnings observation. The company's earnings trend and free cash flow require further evidence. |
| P048, earnings through price weakness | F1, F2 | F1. The deterministic check allows an earnings observation for this lesson. The two filing concepts supply no price or resistance history. |

An unrelated office lease description returned an empty selection for P048. Model output can vary with phrasing. The scanner retains the underlying filing observations for the reader regardless of which references the model selects.

Run `python3 -m unittest -v tests.test_evidence_model` for the boundary checks and the installed-model examples. The model tests probe the requested local revision before running.
