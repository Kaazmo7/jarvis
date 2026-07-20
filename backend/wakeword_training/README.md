# Phase 11 — custom "Jarvis" wake word

Full design/rationale write-up: `VISION.md`'s "Phase 11" section (search for
it) — read that first for *why* this pipeline is shaped the way it is.
This file is the *state* — what's done, what's next, exact commands.

## Where this stands

**Stage 1 (base model) — done.** `data/jarvis.onnx` exists, trained and
evaluated: **89.3% recall, 41.4 false-accepts/hour** on real unrelated
speech. That false-accept rate is too high for real use, but it matches
openWakeWord's own reference recipe's reported result for a base model at
this stage, before their verifier step. Not a bug — the expected midpoint.

**Stage 2 (personal verifier) — blocked on recorded voice samples, not
code.** This is the step that actually fixes the false-accept rate (the
reference recipe's own demo: unusable → <1/hour).

## What to do next

1. **If `data/my_voice/positive/` and `data/my_voice/negative/` don't exist
   yet or are empty**, the user needs to record two sets of short clips —
   *any* common audio format works (m4a, mp3, wav — the scripts convert
   automatically, no manual conversion, no ffmpeg install needed):
   - 5–10 clips of them saying **"Jarvis"** naturally, one word per file →
     `data/my_voice/positive/`
   - 5–10 clips of them saying **anything else** (a sentence or two of
     ordinary speech, unrelated to the wake word) → `data/my_voice/negative/`
   - Any recorder works: Windows' built-in Voice Recorder app, a phone voice
     memo app, etc. Just drop the files into those two folders.

   If those folders already have files, skip straight to step 2.

2. **Train the verifier:**
   ```
   cd backend
   .venv\Scripts\python.exe wakeword_training\05_train_verifier.py
   ```
   Produces `data/jarvis_verifier.pkl`. Needs at least 3 clips in each folder
   (5–10 is better).

3. **Re-evaluate with the verifier active** (auto-detected if present):
   ```
   .venv\Scripts\python.exe wakeword_training\04_evaluate.py
   ```
   Compare against the stage-1 numbers above. Target: false-accept rate
   drops by roughly an order of magnitude or more, similar to the reference
   recipe's demo. If it doesn't improve much, more/better voice samples
   (quieter, from-across-the-room, varied pace) are the first thing to try
   before assuming something's broken — the verifier is a tiny logistic
   regression, it's very sensitive to the quality of what it's given.

4. **If the numbers look good, wire it into the live app** (not done yet —
   deliberately left for after real numbers exist, per VISION.md's Phase 11
   section):
   - Add a config field (e.g. `WAKEWORD_MODEL`, default `hey_jarvis` — same
     off-by-default precedent as every other experimental voice feature) so
     switching wake words is a Settings change, not a code change.
   - `voice.py`'s `_wakeword()`/`predict_wakeword()`/`WAKEWORD_NAME` are the
     integration point — point them at `data/jarvis.onnx` +
     `data/jarvis_verifier.pkl` (via `WakewordModel`'s
     `custom_verifier_models`/`custom_verifier_threshold` kwargs) when the
     new config selects it.
   - Mirror the change across all three wake/silence machines (`device.py`,
     `local_voice.py`, `satellite/`) per the project's established
     mirror-don't-extract convention for voice code — do not try to unify
     them.
   - A real threshold-tuning pass against live speech is expected, same
     caveat every voice milestone since Phase 10 has carried — don't expect
     the first threshold to be right without live testing.
   - Copy `data/jarvis.onnx` + `data/jarvis_verifier.pkl` into
     `backend/voice_models/` (or wherever the config field points) — they
     currently live in the gitignored `data/` dir and won't ship anywhere on
     their own.

## Re-running stage 1 from scratch (shouldn't be necessary)

`01_prepare_negative_speech.py` → `02_generate_positive_clips.py` →
`03_train_base_model.py` → `04_evaluate.py`, in that order. Needs
`pip install -r wakeword_training/requirements.txt` (training-only deps,
not in the main `requirements.txt`) plus the negative-data downloads
documented in VISION.md's Phase 11 section if `data/` was ever deleted.
