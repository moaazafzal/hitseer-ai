import { useEffect, useRef, useState } from "react";

// App Store preview videos are HLS streams (.m3u8). Safari plays them natively; other browsers load hls.js on
// demand, only when a preview is opened, so it never weighs on the page bundle. MP4 / WebM play natively.
// Previews start muted (like the App Store); the controls unmute them.

export function PreviewVideo({ src, poster }: { src: string; poster?: string | null }) {
  const [open, setOpen] = useState(false);
  if (open) return <Player src={src} poster={poster} />;
  return (
    <button type="button" onClick={() => setOpen(true)} title="Play the preview video (starts muted)"
      className="relative shrink-0 h-64 rounded-lg border border-line overflow-hidden bg-black">
      {poster
        ? <img src={poster} alt="" loading="lazy" referrerPolicy="no-referrer" className="h-full w-auto opacity-90" />
        : <div className="h-full aspect-[9/19]" />}
      <span className="absolute inset-0 flex items-center justify-center" aria-hidden>
        <span className="rounded-full bg-black/60 text-white w-12 h-12 flex items-center justify-center text-[18px] pl-1">▶</span>
      </span>
      <span className="sr-only">Play the preview video</span>
    </button>
  );
}

function Player({ src, poster }: { src: string; poster?: string | null }) {
  const ref = useRef<HTMLVideoElement>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const video = ref.current;
    if (!video) return;
    let stopped = false;
    let hls: { destroy(): void } | null = null;
    const play = () => { video.play().catch(() => undefined); };
    const native = () => {
      video.onerror = () => setError("The preview could not be loaded.");
      video.src = src;
      play();
    };
    if (!/\.m3u8(\?|$)/i.test(src)) {
      native();
    } else {
      // hls.js first: Chrome 158 answers canPlayType("application/vnd.apple.mpegurl") with "maybe" and then fails
      // Apple's preview streams (MEDIA_ERR_SRC_NOT_SUPPORTED). Native HLS only where hls.js cannot run (iPhone Safari).
      const nativeOrFail = () => (video.canPlayType("application/vnd.apple.mpegurl") ? native() : setError("This browser cannot play the preview."));
      import("hls.js")
        .then(({ default: Hls }) => {
          if (stopped) return;
          if (!Hls.isSupported()) return nativeOrFail();
          const h = new Hls();
          hls = h;
          h.on(Hls.Events.ERROR, (_event, data) => { if (data.fatal) setError("The preview could not be loaded."); });
          h.on(Hls.Events.MANIFEST_PARSED, play);
          h.loadSource(src);
          h.attachMedia(video);
        })
        .catch(() => { if (!stopped) nativeOrFail(); });
    }
    return () => {
      stopped = true;
      hls?.destroy();
    };
  }, [src]);

  return (
    <div className="shrink-0">
      <video ref={ref} poster={poster || undefined} controls muted playsInline className="h-64 rounded-lg border border-line bg-black" />
      {error && (
        <div className="text-[12px] text-ink-2 mt-1 max-w-[220px]">
          {error} <a className="link" href={src} target="_blank" rel="noreferrer noopener">Open the stream ↗</a>
        </div>
      )}
    </div>
  );
}
