import { useLayoutEffect, useRef, type ReactNode } from 'react';

const LINE_INTERVAL = 105;
const FADE_DURATION = 320;

type Line = { top: number; bottom: number; center: number };
type Fade = { from: number; to: number; started: number; startOpacity: number };

function lineBreaks(content: HTMLElement, height: number) {
  const top = content.getBoundingClientRect().top;
  const walker = document.createTreeWalker(content, NodeFilter.SHOW_TEXT);
  const range = document.createRange();
  const lines: Line[] = [];
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    if (!node.textContent?.trim()) continue;
    range.selectNodeContents(node);
    for (const rect of Array.from(range.getClientRects())) {
      if (!rect.width || !rect.height) continue;
      lines.push({ top: rect.top - top, bottom: rect.bottom - top, center: (rect.top + rect.bottom) / 2 - top });
    }
  }
  lines.sort((a, b) => a.center - b.center);
  const rows: Line[] = [];
  for (const line of lines) {
    const row = rows.at(-1);
    if (row && Math.abs(line.center - row.center) < 6) {
      row.top = Math.min(row.top, line.top);
      row.bottom = Math.max(row.bottom, line.bottom);
    } else rows.push(line);
  }
  const stops = rows.slice(0, -1).map((row, index) => {
    const next = rows[index + 1];
    return Math.min(height, Math.max(row.bottom, (row.bottom + next.top) / 2));
  });
  return [...stops, height];
}

export function LineReveal({ children, initialHeight = 0, onReveal, liveText }: {
  children: ReactNode;
  initialHeight?: number;
  onReveal?: (height: number) => void;
  liveText?: string;
}) {
  const frame = useRef<HTMLDivElement>(null);
  const content = useRef<HTMLDivElement>(null);
  const measureAppend = useRef<() => void>();
  const settings = useRef({ initialHeight, onReveal });
  useLayoutEffect(() => { settings.current.onReveal = onReveal; }, [onReveal]);

  useLayoutEffect(() => {
    const outer = frame.current;
    const inner = content.current;
    if (!outer || !inner) return;
    let frameId = 0;
    let height = 0;
    let width = 0;
    let visible = settings.current.initialHeight;
    let nextLineAt = 0;
    let stops: number[] = [];
    let fades: Fade[] = [];

    function paint(now: number) {
      if (!outer || !inner) return;
      frameId = 0;
      if (now >= nextLineAt && visible < height) {
        const to = stops.find(stop => stop > visible + 1) ?? height;
        fades.push({ from: visible, to, started: now, startOpacity: 0 });
        visible = to;
        nextLineAt = now + (height - visible > 400 ? 70 : LINE_INTERVAL);
      }
      fades = fades.filter(fade => now - fade.started < FADE_DURATION);
      outer.style.height = visible < height ? `${visible}px` : '';
      settings.current.onReveal?.(visible);
      if (fades.length) {
        // Hard stops keep opacity uniform across each wrapped line while it fades in.
        const bands = fades.map(({ from, to, started, startOpacity }) => {
          const progress = Math.max(0, (now - started) / FADE_DURATION);
          const alpha = 1 - (1 - startOpacity) * (1 - progress) ** 2;
          return `rgba(0,0,0,${alpha}) ${from}px ${to}px`;
        });
        inner.style.maskImage = `linear-gradient(to bottom, black 0px ${fades[0].from}px, ${bands.join(', ')}, transparent ${visible}px)`;
      } else inner.style.maskImage = '';
      if (visible < height || fades.length) frameId = requestAnimationFrame(paint);
    }

    function measure(appended = false) {
      if (!outer || !inner || !inner.offsetWidth) return;
      const nextHeight = inner.offsetHeight;
      const nextWidth = inner.offsetWidth;
      if (nextHeight === height && nextWidth === width) {
        // Text can extend the last wrapped line without resizing the browser box.
        if (appended && height && visible >= height && !fades.length) {
          fades.push({ from: stops.at(-2) ?? 0, to: height, started: performance.now(), startOpacity: 0.35 });
          if (!frameId) frameId = requestAnimationFrame(paint);
        }
        return;
      }
      if (width && (nextWidth !== width || nextHeight < height)) {
        visible = visible >= height ? nextHeight : Math.min(visible, nextHeight);
        fades = [];
      }
      height = nextHeight;
      width = nextWidth;
      visible = Math.min(visible, height);
      stops = lineBreaks(inner, height);
      outer.style.height = visible < height ? `${visible}px` : '';
      if (!frameId) frameId = requestAnimationFrame(paint);
    }

    measure();
    measureAppend.current = () => measure(true);
    const observer = new ResizeObserver(() => measure());
    observer.observe(inner);
    return () => {
      measureAppend.current = undefined;
      observer.disconnect();
      cancelAnimationFrame(frameId);
      outer.style.height = '';
      inner.style.maskImage = '';
    };
  }, []);

  const previousText = useRef(liveText);
  useLayoutEffect(() => {
    if (liveText && previousText.current !== liveText) measureAppend.current?.();
    previousText.current = liveText;
  }, [liveText]);

  return <div ref={frame} data-qa-line-reveal className="overflow-hidden">
    <div ref={content} className="flow-root">{children}</div>
  </div>;
}
