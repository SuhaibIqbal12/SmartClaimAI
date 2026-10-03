/* Continuous PCM16 resampling: interpolation state survives render blocks. */
class ClaimPcmCapture extends AudioWorkletProcessor {
  constructor() {
    super();
    this.active = true;
    this.index = 0;
    this.nextSample = 0;
    this.previous = 0;
    this.ratio = sampleRate / 16000;
    this.samples = new Int16Array(320);
    this.used = 0;
    this.port.onmessage = event => {
      if (event.data === 'stop') {
        this.active = false;
        this.port.onmessage = null;
      }
    };
  }
  process(inputs, outputs) {
    for (const channel of outputs[0] || []) channel.fill(0);
    if (!this.active) return false;
    const input = inputs[0]?.[0];
    if (!input) return true;
    for (const current of input) {
      while (this.nextSample <= this.index) {
        const weight = this.index === 0 ? 1 : this.nextSample - (this.index - 1);
        const value = Math.max(-1, Math.min(1, this.previous * (1 - weight) + current * weight));
        this.samples[this.used++] = Math.round(value < 0 ? value * 32768 : value * 32767);
        if (this.used === this.samples.length) {
          this.port.postMessage(this.samples.buffer, [this.samples.buffer]);
          this.samples = new Int16Array(320);
          this.used = 0;
        }
        this.nextSample += this.ratio;
      }
      this.previous = current;
      this.index++;
    }
    return true;
  }
}
registerProcessor('claim-pcm-capture', ClaimPcmCapture);
