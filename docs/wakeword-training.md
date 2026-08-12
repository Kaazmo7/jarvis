# Custom “Jarvis” wake word

Jarvis ships with the more reliable `hey_jarvis` wake word. The bare `Jarvis`
model is deliberately disabled until it has a personal verifier: its synthetic
base model was measured at too many false wakes for an always-on room mic.

To enable it, record 5–10 short clips of yourself saying “Jarvis” naturally
and 5–10 clips of ordinary speech. Put them in:

```text
backend/wakeword_training/data/my_voice/positive/
backend/wakeword_training/data/my_voice/negative/
```

Then run the existing local training and evaluation scripts:

```powershell
cd backend
.venv\Scripts\python.exe wakeword_training\05_train_verifier.py
.venv\Scripts\python.exe wakeword_training\04_evaluate.py
```

Only if the false-accept rate is acceptable, copy these trained artifacts into
`backend/voice_models/`:

```text
jarvis.onnx
jarvis.onnx.data
jarvis_verifier.pkl
```

Then choose `jarvis` in Settings → Voice → Wake word and restart Jarvis. If
the verifier file is absent, Jarvis reports the wake word as unavailable rather
than silently using the noisy base model.
