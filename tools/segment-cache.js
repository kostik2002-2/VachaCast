/* Bounded, memory-only compressed segment reserve for the private HLS test.
 * MSE remains short; the downloaded MP3 reserve is measured separately.
 * No Service Worker, persistent storage, or synthetic future audio. */
window.VachaCastSegmentCache = {
  create(Hls) {
    const entries = new Map();
    const manifestUrl = new URL('/hls/live.m3u8', location.href).href;
    const maxBytes = 40 * 1024 * 1024;
    let bytes = 0, active = true, timer = 0, busy = false;
    const controller = new AbortController();
    const urlKey = url => new URL(url, location.href).href;
    function put(url, data) {
      if (!active) return;
      window.VachaCastPlaybackView?.ingest(url,data);
      url = urlKey(url);
      const size = typeof data === 'string' ? data.length * 2 : data.byteLength;
      const previous = entries.get(url);
      if (previous) bytes -= previous.size;
      // Save an independent copy: hls.js can transfer/neuter its input buffer.
      entries.set(url, {data: typeof data === 'string' ? data : data.slice(0), size});
      bytes += size;
      while (bytes > maxBytes && entries.size) {
        const key = entries.keys().next().value;
        bytes -= entries.get(key).size; entries.delete(key);
      }
    }
    class Loader extends Hls.DefaultConfig.loader {
      load(context, config, callbacks) {
        this.cacheAborted = false;
        const found = entries.get(urlKey(context.url));
        if (found) {
          this.context = context;
          const stats = this.stats;
          stats.loading.start = stats.loading.first = stats.loading.end = performance.now();
          stats.loaded = stats.total = found.size; stats.chunkCount = 1;
          queueMicrotask(() => {
            if (this.cacheAborted) return;
            callbacks.onSuccess({url: context.url, data: typeof found.data === 'string' ? found.data : found.data.slice(0), code: 200}, stats, context, null);
          });
          return;
        }
        super.load(context, config, {
          ...callbacks,
          onSuccess: (response, stats, ctx, details) => {
            if (urlKey(ctx.url).startsWith(new URL('/hls/', location.href).href)) put(ctx.url, response.data);
            callbacks.onSuccess(response, stats, ctx, details);
          }
        });
      }
      abort() { this.cacheAborted = true; super.abort(); }
      destroy() { this.cacheAborted = true; super.destroy(); }
    }
    async function refresh() {
      if (!active || busy) return;
      busy = true;
      try {
        const response = await fetch(manifestUrl, {cache:'no-store', signal:controller.signal});
        if (!response.ok) throw new Error('HLS manifest '+response.status);
        const text = await response.text();
        const urls = text.split(/\r?\n/).filter(line => /^[a-f0-9]{16}-\d{10}\.mp3$/.test(line)).map(line => new URL(line, manifestUrl).href);
        if (!urls.length) throw new Error('No published HLS segments');
        put(manifestUrl, text);
        const keep = new Set([manifestUrl, ...urls]);
        for (const [key, item] of entries) if (!keep.has(key)) { bytes -= item.size; entries.delete(key); }
        const needed = urls.filter(url => !entries.has(url));
        let next = 0;
        await Promise.all(Array.from({length:4}, async () => {
          while (active && next < needed.length) {
            const url = needed[next++];
            const r = await fetch(url, {cache:'no-store', signal:controller.signal});
            if (!r.ok) throw new Error('HLS segment '+r.status);
            put(url, await r.arrayBuffer());
          }
        }));
      } catch (error) {
        // Offline is expected. Keep the last real manifest and already fetched
        // fragments; never pretend that missing fragments are cached.
      } finally {
        busy = false;
        if (active) timer = setTimeout(refresh, 3000);
      }
    }
    return {
      Loader,
      start() { void refresh(); },
      stop() { active=false; clearTimeout(timer); controller.abort(); entries.clear(); bytes=0; },
      measure(hls, time, mediaAhead) {
        const details = hls.latestLevelDetails || hls.levels[hls.currentLevel]?.details;
        // MSE can retain the first seconds after the live server window slides
        // past them; prove coverage of the union, not just the JS map alone.
        let end = time + mediaAhead;
        for (const fragment of details?.fragments || []) {
          const finish = fragment.start + fragment.duration;
          if (finish <= end) continue;
          if (fragment.start > end + .05 || !entries.has(urlKey(fragment.url))) break;
          end = finish;
        }
        return {reserveAhead:Math.max(0,end-time), cacheBytes:bytes, cacheSegments:[...entries.keys()].filter(url=>url.endsWith('.mp3')).length};
      }
    };
  }
};
