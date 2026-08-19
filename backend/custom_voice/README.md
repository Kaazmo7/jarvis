# Authorized Custom Jarvis Voice

This folder prepares a **locally-run Piper voice**. Keep only recordings and
models you are authorized to use. The raw dataset, intermediate training files,
and exported model are intentionally ignored by Git.

## 1. Record and transcribe

Make a single-speaker dataset with quiet, consistent microphone placement and
no music, room echo, compression artifacts, or other speakers. Use 16-bit PCM,
mono WAV clips at 22,050 Hz; each clip should be 1–15 seconds long. Thirty
minutes is the minimum accepted by the validator; 60–90 minutes produces a
more usable voice.

Create this layout:

```text
backend/custom_voice/dataset/
  metadata.csv
  wav/
    0001.wav
    0002.wav
```

`metadata.csv` has no header and uses a pipe between the filename stem and its
exact spoken transcript:

```text
0001|Good evening. How may I assist?
0002|I have prepared the room for gaming.
```

Validate it before training:

```powershell
.\backend\.venv\Scripts\python.exe backend\custom_voice\validate_dataset.py backend\custom_voice\dataset
```

## 2. Train in a separate Linux/WSL environment

Piper's official training process uses preprocessing, fine-tuning from a
compatible checkpoint, and ONNX export. It is best run with an NVIDIA GPU;
training on a CPU is impractically slow. Follow Piper's current training guide
for the training environment and commands:

<https://github.com/rhasspy/piper/blob/master/TRAINING.md>

Use the single-speaker LJSpeech input format, `en-us`, and 22,050 Hz. Fine-tune
a medium-quality English checkpoint rather than training from scratch. Preserve
the dataset and training outputs outside the repository.

## 3. Install the exported local model

Copy both files from Piper's ONNX export into the installed Jarvis data folder:

```text
<Jarvis data root>/backend/voice_models/jarvis-custom.onnx
<Jarvis data root>/backend/voice_models/jarvis-custom.onnx.json
```

For a packaged app, the data root is normally `C:\Users\<you>\.jarvis`; in a
development checkout it is this repository. Both files must have the same base
filename.

In Jarvis **Settings → Voice**, select `custom_piper` under **Text-to-speech
voice**, keep `jarvis-custom.onnx` as the model filename, and use **Test
speakers**. Select Kokoro again at any time to return to the bundled voice.

## Privacy and quality checklist

- Keep original recordings and transcripts private and encrypted where possible.
- Do not mix different microphones, rooms, actors, or background music.
- Check every transcript against its clip; inaccurate transcripts damage voice
  quality more than a larger dataset helps.
- Test names, dorm-scene phrases, contractions, and technical words after the
  first export. Add clean recordings for persistent pronunciation problems and
  fine-tune again.
