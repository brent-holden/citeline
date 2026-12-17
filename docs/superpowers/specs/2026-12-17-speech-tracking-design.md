# Speech tracking — research and prototype (2026-12-17)

Goal: listen to the speaker and highlight script words as they are said,
scrolling the prompter to follow the voice instead of a fixed wpm.

## How Textream does it

Apple `SFSpeechRecognizer` with partial results (plus optional local
Parakeet/Moonshine/Whisper). Each partial transcript is aligned against the
script after an anchor offset with two fuzzy matchers (character-level and
word-level, each allowed to skip up to 5 words of speech or script), the
offsets are combined, and the position only ever moves forward. Read words are
dimmed to 0.3 opacity, the current word 0.6. Manual jumps re-anchor matching.

## Engine choice: sherpa-onnx (Apache-2.0)

| Engine | Python 3.15 | Streaming | Notes |
|---|---|---|---|
| **sherpa-onnx 2.0.4** | cp315 wheel, bundles onnxruntime | true streaming | chosen |
| Vosk 0.3.45 | py3 wheel | streaming | 2022-era models; fallback |
| Moonshine | py3 wheel | streaming | not import-tested |
| faster-whisper | blocked (no onnxruntime cp315) | no | — |
| whisper.cpp | cp315 | sliding window, seconds of lag | too slow for tracking |

Measured on this workstation (16 threads), model
`sherpa-onnx-streaming-zipformer-en-20M-2023-02-17` int8 (~45 MB of int8
files), 1 thread, espeak-ng audio fed in 100 ms chunks:

- real-time factor **0.016** (22.7 s of audio decoded in 0.37 s of CPU)
- words appear **~0.3 s** after they are spoken
- recognition errors seen: took→"to", merge→"merged", batches→"marshes" —
  all absorbed by fuzzy matching

Gotcha: in a venv/RPM layout the core wheel lands in `lib/` and the extension
in `lib64/`; import needs `LD_LIBRARY_PATH=.../sherpa_onnx/lib` (or a preload).

## Matcher

Port of Textream's word-level matcher (normalise to `[a-z0-9]`, exact match
for ≤2 letters, prefix / 60 % shared prefix / length-scaled Levenshtein
otherwise; skip up to 5 words of speech or script, confirmed by the next
pair; forward only; re-anchor when the recogniser ends an utterance), plus one
addition: **re-acquire** — if the last 3 spoken words matched nothing nearby,
look for them as a run up to 60 words ahead. Textream's 5-word window lost the
speaker after a skipped 12-word sentence; with re-acquire it tracked to the
end.

Prototype results on a 57-word script:

- verbatim read: 56/57 words tracked in order (last word misrecognised)
- ad-lib aside + two skipped passages: 57/57; tracking holds during the
  aside and resumes

## Integration plan

1. `teleprompter/speech/matcher.py` — pure Python, unit-tested (no audio).
2. `teleprompter/speech/listener.py` — GStreamer
   `pulsesrc ! audioconvert ! audioresample ! audio/x-raw,format=S16LE,rate=16000,channels=1 ! appsink`,
   decode on a worker thread, post word offsets to the UI with `GLib.idle_add`.
   Feed upcoming script words as sherpa `hotwords`.
3. `PromptView`: per-word Pango attributes — spoken words dimmed, current word
   highlighted; scroll target follows the current word's line (smoothed).
4. Drop-down: a mic toggle next to play; "Follow voice" replaces the fixed-wpm
   clock while on. Clicking text re-anchors the matcher.
5. Model: download on first enable to `$XDG_DATA_HOME/teleprompter/models`
   (keeps packages small; Flatpak then needs `--share=network`), with a
   progress row in Settings.
6. Packaging: vendor the sherpa-onnx wheels (RPM/deb/Flatpak — none of the
   distros package it); Flatpak needs `--socket=pulseaudio` (no mic portal
   exists yet), use `pulsesrc`, not `pipewiresrc`.

## Status (v0.3.0): implemented — English only

Shipped as "voice follow" in the drop-down: `teleprompter/speech/`
(matcher, model registry/downloader, sherpa-onnx engine, GStreamer listener)
and `teleprompter/voice_follow.py`. **English only**: the one registered
model is English. `ModelSpec.language` / `model_for(language)` and the
`voice_language` setting exist so other languages can be added by
registering models (sherpa-onnx has streaming models for e.g. Chinese,
French, German, Korean, and bilingual zh-en); the matcher's normalisation is
already Unicode-aware, but languages without spaces between words (Chinese,
Japanese) will need character-level matching.

Deviations from the plan: no hotwords (greedy search is accurate enough on
the test clips; hotwords need modified beam search); the highlight colours
spoken words rather than dimming them, per the request to "highlight them as
I continue speaking". The in-window prompter doesn't support voice follow.

## Status (v0.4.0): 35 languages

`speech/model.py` is now a catalogue of ten streaming models (all from the
k2-fsa asr-models release, all test-decoded with sherpa-onnx 2.0.4):
dedicated models for en, de, fr, es (Kroko, CC-BY-SA), ru, zh (CTC), ko, ja
(Vosk/Kaldi via `from_kaldi`), mixed zh+en (X-ASR), and Nemotron 3.5 (35
languages, `stream.set_option("language", code)`, 4 threads). Each language's
first model is recommended; Settings has a searchable language list, a model
choice, and download/remove. The matcher tokenises Han/kana/Thai per
character (NFKC + casefold) and weights those characters for re-acquisition.

Languages without a streaming model other than Nemotron: it, pt, nl, pl, tr,
hi, he, the Nordic and most Eastern European languages. Kroko has community
models for some of these upstream that aren't converted for sherpa-onnx yet.
