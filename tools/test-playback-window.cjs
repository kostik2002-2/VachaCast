/* Exercise the real playback module without requiring a browser installation.
 * This checks metadata state; decoder and browser acceptance remain separate. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

function tag(events) {
  const payload = Buffer.concat([
    Buffer.from('org.vachacast.timeline.v1\0'),
    Buffer.from(JSON.stringify({schema_version: 1, events})),
  ]);
  const frame = Buffer.alloc(10);
  frame.write('PRIV'); frame.writeUInt32BE(payload.length, 4);
  const size = payload.length + 10;
  return Buffer.concat([
    Buffer.from([73, 68, 51, 3, 0, 0, (size >> 21) & 127, (size >> 14) & 127, (size >> 7) & 127, size & 127]),
    frame, payload,
  ]);
}
const song = n => ({id: String(n).repeat(64), title: `Track ${n}`, artist: 'Test', album: 'Lab', art: `/covers/${String(n).repeat(64)}.webp`});
const event = (play, offset, elapsed) => ({play_id: play, played_at: play * 100, duration: 30, offset_seconds: offset, elapsed_seconds: elapsed, song: song(play)});
const fragment = (n, start) => ({url: `http://lab.invalid/hls/segment-${n}.mp3`, start});
let offline = false, requests = 0;
const audio = {currentTime: 4, paused: false};
const context = {Uint8Array, DataView, TextDecoder, URL, AbortController,
  location: {href: 'http://lab.invalid/'}, navigator: {onLine: true},
  document: {querySelector: () => audio},
  setInterval: () => 0,
  fetch: async path => {
    requests++;
    if (offline) throw Error('Disconnected');
    if(path.startsWith('/api/playback/gallery')) {
      const play=Number(new URL(path,'http://lab.invalid').searchParams.get('play_id'))||1;
      const row=n=>({play_id:n,played_at:n*100,duration:30,playlist:'Music',song:song(n)});
      return {ok:true,json:async()=>({now_playing:row(play),song_history:play>1?[row(play-1)]:[],upcoming:[row(play+1)],is_online:true})};
    }
    return {ok: true, blob: async () => new Blob(['fixture'], {type: 'image/webp'})};
  },
};
context.window = context;
vm.createContext(context);
vm.runInContext(fs.readFileSync(require.resolve('./playback-view.js'), 'utf8'), context);
const api = context.VachaCastPlaybackView;
const first = fragment(0, 0), second = fragment(1, 6);
const hls = {latestLevelDetails: {fragments: [first, second]}};

(async () => {
  api.start(hls);
  api.ingest(first.url, tag([event(1, 0, 0)]));
  api.ingest(second.url, tag([event(1, 0, 6), event(2, 3, 0)]));
  await new Promise(resolve => setImmediate(resolve));
  await api.presentation();
  assert.equal(api.progress().elapsed, 4);
  audio.paused = true;
  const frozen = api.progress().elapsed;
  await new Promise(resolve => setTimeout(resolve, 20));
  assert.equal(api.progress().elapsed, frozen);

  // A paused listener still has old audio buffered when the live window moves.
  hls.latestLevelDetails.fragments = [second];
  assert.equal(api.debug()?.play_id, 1, 'sliding manifest must retain buffered metadata');
  await api.presentation();
  assert.equal(api.progress().elapsed, 4);
  audio.paused = false;
  audio.currentTime = 9;
  assert.equal(api.debug().play_id, 2);
  await api.presentation();
  assert.equal(api.progress().elapsed, 0);
  assert.equal(api.snapshot().song_history[0].song.title, 'Track 1');

  offline = true; context.navigator.onLine = false;
  const before = requests;
  const currentArt = api.snapshot().now_playing.song.art;
  assert.equal(api.isArtworkURL(currentArt), true);
  audio.currentTime = 4;
  assert.equal(api.debug().play_id, 1, 'backward seek restores the old play');
  const previousArt = api.snapshot().now_playing.song.art;
  assert.equal(api.isArtworkURL(previousArt), true);
  assert.notEqual(currentArt, previousArt);
  assert.equal(requests, before, 'cached artwork needs no network');
  api.stop();
  assert.equal(api.isArtworkURL(currentArt), false);
  assert.equal(api.debug(), null);
  api.start({latestLevelDetails: {fragments: []}});
  assert.equal(api.debug(), null, 'a new HLS session must not inherit old cues');
  api.stop();
  console.log('PASS: sliding window, pause, track boundary, backward seek, cached artwork and session reset');
})().catch(error => {api.stop(); console.error(error); process.exitCode = 1;});
