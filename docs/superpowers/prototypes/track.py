import sys, wave, array, os
import sherpa_onnx
from matcher import Matcher
M = os.path.expanduser("~/.cache/tp-stt/sherpa-onnx-streaming-zipformer-en-20M-2023-02-17/")
rec = sherpa_onnx.OnlineRecognizer.from_transducer(tokens=M+"tokens.txt",
    encoder=M+"encoder-epoch-99-avg-1.int8.onnx", decoder=M+"decoder-epoch-99-avg-1.int8.onnx",
    joiner=M+"joiner-epoch-99-avg-1.int8.onnx", num_threads=1, enable_endpoint_detection=True)
script = open(sys.argv[2]).read()
m = Matcher(script); raw = script.split()
w = wave.open(sys.argv[1]); sr = w.getframerate()
samples = [s/32768 for s in array.array("h", w.readframes(w.getnframes()))]
st = rec.create_stream(); chunk = int(sr*0.1); shown = 0
for i in range(0, len(samples), chunk):
    st.accept_waveform(sr, samples[i:i+chunk])
    while rec.is_ready(st): rec.decode_stream(st)
    n = m.feed(rec.get_result(st))
    if n != shown:
        print(f"{(i+chunk)/sr:5.1f}s  [{n:2d}/{len(raw)}] …{' '.join(raw[max(0,n-6):n])} ▏{' '.join(raw[n:n+3])}"); shown = n
    if rec.is_endpoint(st): rec.reset(st); m.new_utterance()
print("final", m.committed, "of", len(m.words))
