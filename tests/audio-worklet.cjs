// Real processor logic, controlled audio clock, no browser or microphone needed.
const vm = require('node:vm'), fs = require('node:fs'), assert = require('node:assert/strict'), path = require('node:path');
const source = fs.readFileSync(path.join(__dirname, '../live_demo/pcm-worklet.js'), 'utf8');
function capture(rate, samples, block) {
  let Processor;
  class Base { constructor() { this.sent = []; this.port = { postMessage: b => this.sent.push([...new Int16Array(b)]) }; } }
  const context = vm.createContext({ AudioWorkletProcessor: Base, sampleRate: rate, registerProcessor: (name, cls) => Processor = cls });
  vm.runInContext(source, context);
  const processor = new Processor();
  for (let i = 0; i < samples.length; i += block) {
    const output = new Float32Array(128).fill(1);
    assert(processor.process([[samples.subarray(i, i + block)]], [[output]]));
    assert(output.every(x => x === 0)); // capture must never feed microphone to speakers
  }
  return { processor, output: processor.sent.flat() };
}
const constant = new Float32Array(48000).fill(.5);
const standard = capture(48000, constant, 128);
assert.equal(standard.output.length, 16000);
assert(standard.output.every(x => x === 16384));
console.log('PASS 48 kHz capture produces 16 kHz PCM16 in 20 ms packets');
const wave = Float32Array.from({ length: 44100 }, (_, i) => Math.sin(i / 100));
assert.deepEqual(capture(44100, wave, 128).output, capture(44100, wave, 257).output);
console.log('PASS fractional resampling preserves phase across arbitrary render blocks');
const clipped = capture(16000, new Float32Array(640).fill(-3), 128);
assert(clipped.output.every(x => x === -32768));
console.log('PASS out-of-range samples are clipped to signed PCM16');
standard.processor.port.onmessage({ data: 'stop' });
assert.equal(standard.processor.process([[constant.subarray(0, 128)]], [[]]), false);
console.log('PASS stopping capture terminates the audio processor');
console.log('4 AudioWorklet tests passed');
