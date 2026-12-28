# C-08: Ten approved documents

**Owner:** Role C (name: Jiten)  **Size:** S  **Needs:** —  **Stage:** 2
**Status:** To do

## Goal
Anshin answers common questions from about 10 approved documents instead of 3. This comes before
the call lab, because its scenarios ask about them.

## Keys and accounts needed
None. A Kannada and a Hindi speaker read the texts.

## Files you may edit
- `data/approved_docs/{en,kn,hi}/`, `prompts/system.md` or `tools/hospital_info.py` (the list of
  topics), `evals/conversations/05-*.yaml`.

## Files you must not touch
- The three documents that exist, unless a fact changes.

## Steps
1. Seven new documents, each in kn, hi and en: directions, insurance and cashless, blood test
   preparation, ultrasound preparation, discharge, collecting reports, first visit (what to bring).
2. No medicine names, no doses, no medical advice. Mark each one as demo content.
3. **Test 05 asks about car parking as its "not in the documents" question.** Leave parking out of
   the directions document, or give test 05 another question.
4. **Fix test 05, which passes only sometimes** (27 December: it failed 2 of 4 runs). When a
   document is returned that does not answer the question, the LLM says "someone will call you" but
   no ticket is opened. Code must open the ticket whenever a callback is promised.
5. Check the search: two questions per document in each language find the right document, and five
   questions outside the documents find nothing at `RAG_MIN_SCORE` 0.80.

## Done when
- [ ] Ten documents in three languages; `/status` shows RAG `ready` with the new chunk count.
- [ ] The search check above passes; the questions and scores are in Notes.
- [ ] Tests 04 and 05 pass.
- [ ] A speaker of each language has read the texts, or Notes says that nobody has.

## Test
```bash
docker compose restart api && curl -s http://localhost:8000/status
make eval-conversations CASES="04 05"
```

## Notes
- Search scores for five wordings of the parking question: 0.76 to 0.79, against the cut-off of 0.80.
  A real question ("OPD timings?") scores 0.91. More documents will make close calls more common.

## Hand-off
C-09 uses these documents in its "rescheduling and prep" scenarios.
