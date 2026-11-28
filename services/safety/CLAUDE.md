# services/safety (owner: anurag)

The safety ML service (`/classify`, `/keywords`, `/distress`, `/health`). Port 8100, internal only.

- **Keyword rules always work.** They come from `data/safety/keywords.{en,kn,hi}.yaml` through `anshin_core.safety.keywords` (the same code the engine runs in-process). Never make keywords depend on a model.
- **IndicBERT returns `{"status": "unavailable"}` if there are no fine-tuned weights** at `INDICBERT_WEIGHTS_DIR` or torch/transformers aren't installed (`--build-arg INSTALL_ML=true`). Never raise and never block startup on it.
- **emotion2vec runs only when `ENABLE_EMOTION2VEC=true`.** Otherwise `/distress` returns `unavailable`.
- **If this service is down or slow, the engine must fall back to rules only**, with a lower bar (a MEDIUM keyword counts as HIGH; `anshin_core/safety/scorer.py`). The engine calls `/classify` with `SAFETY_TIMEOUT_MS` (150 ms). Keep responses fast.
- Response shapes match `anshin_core.safety.classifier_client.ClassifierResult`: `{status, urgency, score, ms, model}`.
- No patient identifiers in logs. Log urgency and score, not transcripts.
