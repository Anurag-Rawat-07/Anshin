# services/safety (Role A)

The safety ML service (`/classify`, `/keywords`, `/distress`, `/health`). Port 8100, internal only.

- **Keyword rules always work.** They come from `data/safety/keywords.{en,kn,hi}.yaml` through `anshin_core.safety.keywords` (the same code the engine runs in-process). Never make keywords depend on a model.
- **The classifier is multilingual-e5-small embeddings + a small softmax head** (DECISIONS #29). The head is `data/safety/classifier_head.npz`, trained by `make safety-train` on `data/safety/classifier_seed.jsonl` (cross-validation numbers in `classifier_eval.json`). `classifier_check.jsonl` has sentences that it is never trained on: upset callers who are no emergency, and emergencies in unusual words. After a training, no more of its emergencies may be missed than before. Never copy sentences from `call-lab/scenarios/` into the training file. It returns `{"status": "unavailable"}` until the head and the embedding model (downloaded on first start into the `embed_models` volume) are loaded. Never raise and never block startup on it.
- **emotion2vec is not bundled** (torch + FunASR); `/distress` returns `unavailable`, even with `ENABLE_EMOTION2VEC=true`.
- **If this service is down or slow, the engine must fall back to rules only**, with a lower bar (a MEDIUM keyword counts as HIGH; `anshin_core/safety/scorer.py`). The engine calls `/classify` with `SAFETY_TIMEOUT_MS` (150 ms). Keep responses fast.
- Response shapes match `anshin_core.safety.classifier_client.ClassifierResult`: `{status, urgency, score, ms, model}`.
- No patient identifiers in logs. Log urgency and score, not transcripts.
