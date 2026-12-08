import { useLayoutEffect, useRef, type ReactNode } from 'react';

const LINE_INTERVAL = 75;
const FADE_DURATION = 230;

type Line = { top: number; bottom: number; center: number };
type Fade = { from: number; to: number; started: number };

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

export function LineReveal({ children, initialHeight = 0, onReveal }: {
  children: ReactNode;
  initialHeight?: number;
  onReveal?: (height: number) => void;
}) {
  const frame = useRef<HTMLDivElement>(null);
  const content = useRef<HTMLDivElement>(null);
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
        fades.push({ from: visible, to, started: now });
        visible = to;
        nextLineAt = now + (height - visible > 400 ? 48 : LINE_INTERVAL);
      }
      fades = fades.filter(fade => now - fade.started < FADE_DURATION);
      outer.style.height = visible < height ? `${visible}px` : '';
      settings.current.onReveal?.(visible);
      if (fades.length) {
        // Hard stops keep opacity uniform across each wrapped line while it fades in.
        const bands = fades.map(({ from, to, started }) => {
          const alpha = 1 - (1 - (now - started) / FADE_DURATION) ** 2;
          return `rgba(0,0,0,${alpha}) ${from}px ${to}px`;
        });
        inner.style.maskImage = `linear-gradient(to bottom, black 0px ${fades[0].from}px, ${bands.join(', ')}, transparent ${visible}px)`;
      } else inner.style.maskImage = '';
      if (visible < height || fades.length) frameId = requestAnimationFrame(paint);
    }

    function measure() {
      if (!outer || !inner || !inner.offsetWidth) return;
      const nextHeight = inner.offsetHeight;
      const nextWidth = inner.offsetWidth;
      if (nextHeight === height && nextWidth === width) return;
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
    const observer = new ResizeObserver(measure);
    observer.observe(inner);
    return () => {
      observer.disconnect();
      cancelAnimationFrame(frameId);
      outer.style.height = '';
      inner.style.maskImage = '';
    };
  }, []);

  return <div ref={frame} data-qa-line-reveal className="overflow-hidden">
    <div ref={content} className="flow-root">{children}</div>
  </div>;
}
