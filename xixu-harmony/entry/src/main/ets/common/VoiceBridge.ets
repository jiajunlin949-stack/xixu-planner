import { abilityAccessCtrl, common } from '@kit.AbilityKit';
import { audio } from '@kit.AudioKit';
import { fileIo as fs, picker, hash } from '@kit.CoreFileKit';
import { MessageEvents, worker } from '@kit.ArkTS';
import { webview } from '@kit.ArkWeb';

export class VoiceBridge {
  private context?: common.UIAbilityContext;
  private mic?: audio.AudioCapturer;
  private decoder?: worker.ThreadWorker;
  private parts: Int16Array[] = [];
  private count: number = 0;
  private id: string = '';
  private timer: number = -1;
  private controller: webview.WebviewController;
  constructor(controller: webview.WebviewController) { this.controller = controller; }
  installed(): boolean { return !!this.context && fs.accessSync(this.context.filesDir + '/sensevoice-v1'); }
  hide(): void { if (this.mic) { this.cancel(); } }
  initialize(context: common.UIAbilityContext): void { this.context = context; }

  private report(id: string, state: string, text: string = ''): void {
    this.controller.runJavaScript('window.XixuVoiceResult?.(' + JSON.stringify(id) + ',' +
      JSON.stringify(state) + ',' + JSON.stringify(text) + ')').catch(() => {});
  }

  private async install(directory: string, id: string): Promise<void> {
    const context = this.context;
    if (!context) { throw new Error('页面已关闭。'); }
    const selected = await new picker.DocumentViewPicker(context).select({ maxSelectNumber: 2 });
    if (selected.length !== 2) { throw new Error('请选择模型和词表两个文件。'); }
    const staging = directory + '-' + id;
    fs.mkdirSync(staging);
    try {
      for (const uri of selected) {
        const file = fs.openSync(uri, fs.OpenMode.READ_ONLY);
        try {
          const name = file.name;
          if (name !== 'model.int8.onnx' && name !== 'tokens.txt') { throw new Error('文件名不匹配。'); }
          const size = fs.statSync(file.fd).size;
          if (size < 1 || size > (name === 'tokens.txt' ? 8000000 : 400000000)) { throw new Error('语音文件大小异常。'); }
          const target = staging + '/' + name;
          await fs.copyFile(file.fd, target);
          const expected = name === 'tokens.txt'
            ? 'f449eb28dc567533d7fa59be34e2abca8784f771850c78a47fb731a31429a1dc'
            : 'c71f0ce00bec95b07744e116345e33d8cbbe08cef896382cf907bf4b51a2cd51';
          if ((await hash.hash(target, 'sha256')).toLowerCase() !== expected) {
            throw new Error('语音模型或词表与指定版本不一致。');
          }
        } finally { fs.closeSync(file.fd); }
      }
      if (this.id !== id || !fs.accessSync(staging + '/model.int8.onnx') || !fs.accessSync(staging + '/tokens.txt')) {
        throw new Error('模型配置未完成。');
      }
      fs.renameSync(staging, directory);
    } finally {
      if (fs.accessSync(staging)) {
        for (const name of ['tokens.txt', 'model.int8.onnx']) {
          const path = staging + '/' + name;
          if (fs.accessSync(path)) { fs.unlinkSync(path); }
        }
        fs.rmdirSync(staging);
      }
    }
  }

  start(id: string): boolean {
    if (!this.context || this.id || !/^[a-zA-Z0-9_-]{1,80}$/.test(id)) { return false; }
    this.id = id;
    this.begin(id).catch(() => this.finish(id, 'error', '未能开启听写，请检查 SenseVoice 模型文件和麦克风权限。'));
    return true;
  }

  private async begin(id: string): Promise<void> {
    const context = this.context!;
    const directory = context.filesDir + '/sensevoice-v1';
    if (!fs.accessSync(directory)) {
      await this.install(directory, id);
      this.finish(id, 'ready', '模型已保存，再点麦克风开始听写。');
      return;
    }
    const grant = await abilityAccessCtrl.createAtManager().requestPermissionsFromUser(context, ['ohos.permission.MICROPHONE']);
    if (this.id !== id) { return; }
    if (grant.authResults[0] !== 0) { this.finish(id, 'error', '麦克风权限未开启。'); return; }
    const mic = await audio.createAudioCapturer({
      streamInfo: { samplingRate: audio.AudioSamplingRate.SAMPLE_RATE_16000, channels: audio.AudioChannel.CHANNEL_1,
        sampleFormat: audio.AudioSampleFormat.SAMPLE_FORMAT_S16LE, encodingType: audio.AudioEncodingType.ENCODING_TYPE_RAW },
      capturerInfo: { source: audio.SourceType.SOURCE_TYPE_MIC, capturerFlags: 0 }
    });
    if (this.id !== id) { await mic.release(); return; }
    this.mic = mic;
    mic.on('readData', (buffer: ArrayBuffer) => {
      if (this.mic !== mic || this.count >= 480000) { return; }
      const data = new Int16Array(buffer).slice(0, 480000 - this.count);
      this.parts.push(data); this.count += data.length;
    });
    await mic.start();
    if (this.id !== id) { return; }
    this.timer = setTimeout(() => this.stop(id), 30000);
    this.report(id, 'recording');
  }

  stop(id: string): boolean {
    if (id !== this.id || !this.mic) { return false; }
    const mic = this.mic; this.mic = undefined; clearTimeout(this.timer);
    const samples = new Float32Array(this.count);
    let pos = 0;
    for (const part of this.parts) { for (const value of part) { samples[pos++] = value / 32768; } }
    this.parts = []; this.count = 0;
    mic.stop().catch(() => {}).finally(() => mic.release().catch(() => {}));
    if (!samples.length) { this.finish(id, 'error', '没有收到声音。'); return true; }
    this.report(id, 'decoding');
    try {
      const decoder = new worker.ThreadWorker('entry/ets/workers/VoiceDecode.ets');
      this.decoder = decoder;
      decoder.onmessage = (event: MessageEvents) => {
        const text = event.data as string;
        this.finish(id, text ? 'done' : 'error', text || '未识别到文字，请重试或检查模型文件。');
      };
      decoder.onerror = () => this.finish(id, 'error', '离线识别失败，请检查模型文件。');
      this.timer = setTimeout(() => this.finish(id, 'error', '听写超时，可以重试。'), 60000);
      decoder.postMessage({ samples, directory: this.context!.filesDir + '/sensevoice-v1' });
    } catch (_) { this.finish(id, 'error', '无法启动离线听写。'); }
    return true;
  }

  private finish(id: string, state: string, text: string): void {
    if (id !== this.id) { return; }
    this.close();
    this.report(id, state, text);
  }

  cancel(): void {
    if (this.id) { this.finish(this.id, 'cancel', '听写已取消。'); }
  }

  close(): void {
    this.id = ''; clearTimeout(this.timer);
    const mic = this.mic; this.mic = undefined;
    if (mic) { mic.release().catch(() => {}); }
    this.decoder?.terminate(); this.decoder = undefined;
    this.parts = []; this.count = 0;
  }
}
