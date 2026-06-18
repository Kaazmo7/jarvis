// Buffers incoming mic samples into fixed 1280-sample (80ms @ 16kHz) frames —
// the chunk size openWakeWord expects — before posting to the main thread.
class PCMWorkletProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.buffer = new Float32Array(1280);
    this.offset = 0;
  }

  process(inputs) {
    const channel = inputs[0] && inputs[0][0];
    if (channel) {
      for (let i = 0; i < channel.length; i++) {
        this.buffer[this.offset++] = channel[i];
        if (this.offset === this.buffer.length) {
          this.port.postMessage(this.buffer.slice());
          this.offset = 0;
        }
      }
    }
    return true;
  }
}

registerProcessor("pcm-worklet", PCMWorkletProcessor);
