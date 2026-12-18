import { MessageEvents, worker } from '@kit.ArkTS';
import { OfflineRecognizer, OfflineRecognizerConfig } from 'sherpa_onnx';

worker.workerPort.onmessage = (event: MessageEvents): void => {
  try {
    const config = new OfflineRecognizerConfig();
    const directory: string = event.data.directory;
    config.modelConfig.senseVoice.model = directory + '/model.int8.onnx';
    config.modelConfig.senseVoice.useItn = true;
    config.modelConfig.tokens = directory + '/tokens.txt';
    config.modelConfig.numThreads = 2;
    const recognizer = new OfflineRecognizer(config);
    const stream = recognizer.createStream();
    stream.acceptWaveform({ samples: event.data.samples as Float32Array, sampleRate: 16000 });
    recognizer.decode(stream);
    worker.workerPort.postMessage(recognizer.getResult(stream).text.trim());
  } catch (_) {
    worker.workerPort.postMessage('');
  }
};
