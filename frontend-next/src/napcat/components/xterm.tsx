// Adapted from NapCat WebUI components/xterm.tsx (MIT, bietiaop).
import { FitAddon } from '@xterm/addon-fit';
import { Terminal } from '@xterm/xterm';
import '@xterm/xterm/css/xterm.css';
import clsx from 'clsx';
import { forwardRef, useEffect, useImperativeHandle, useRef } from 'react';


export type XTermRef = {
  write: (
    ...args: Parameters<Terminal['write']>
  ) => ReturnType<Terminal['write']>;
  writeAsync: (data: Parameters<Terminal['write']>[0]) => Promise<void>;
  writeln: (
    ...args: Parameters<Terminal['writeln']>
  ) => ReturnType<Terminal['writeln']>;
  writelnAsync: (data: Parameters<Terminal['writeln']>[0]) => Promise<void>;
  clear: () => void;
  replace: (data: string) => void;
  terminalRef: React.RefObject<Terminal | null>;
};

export interface XTermProps
  extends Omit<React.HTMLAttributes<HTMLDivElement>, 'onInput' | 'onResize'> {
  onInput?: (data: string) => void;
  onKey?: (key: string, event: KeyboardEvent) => void;
  onResize?: (cols: number, rows: number) => void; // 新增属性
}

const XTerm = forwardRef<XTermRef, XTermProps>((props, ref) => {
  const domRef = useRef<HTMLDivElement>(null);
  const terminalRef = useRef<Terminal | null>(null);
  const { className, onInput, onKey, onResize, ...rest } = props;
  useEffect(() => {
    const colors = getComputedStyle(document.documentElement);
    const token = (name: string) => colors.getPropertyValue(`--${name}`).trim();
    const palette = () => ({ background: token('mauve-2'), foreground: token('mauve-12'), black: token('mauve-12'), red: token('red-11'), green: token('jade-11'), yellow: token('amber-11') });
    const terminal = new Terminal({
      allowTransparency: true,
      fontFamily: 'ui-monospace, Consolas, monospace',
      cursorInactiveStyle: 'outline',
      drawBoldTextInBrightColors: false,
      fontSize: 12,
      disableStdin: true,
      convertEol: true,
      theme: palette(),
      lineHeight: 1.2,
    });
    terminalRef.current = terminal;
    const fitAddon = new FitAddon();
    terminal.loadAddon(fitAddon);
    terminal.open(domRef.current!);

    terminal.onData((data) => {
      if (onInput) {
        onInput(data);
      }
    });

    terminal.onKey((event) => {
      if (onKey) {
        onKey(event.key, event.domEvent);
      }
    });

    const resizeObserver = new ResizeObserver(() => {
      fitAddon.fit();
      // 获取当前终端尺寸
      const cols = terminal.cols;
      const rows = terminal.rows;
      if (onResize) {
        onResize(cols, rows);
      }
    });

    const themeObserver = new MutationObserver(() => { terminal.options.theme = palette(); });
    themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ['class'] });
    resizeObserver.observe(domRef.current!);
    fitAddon.fit();
    const fontFamily = token('font-family-mono');
    document.fonts.load(`${terminal.options.fontSize}px ${fontFamily}`).then(() => {
      if (terminalRef.current !== terminal) return;
      terminal.options.fontFamily = fontFamily;
      fitAddon.fit();
    }).catch(() => {});
    return () => {
      themeObserver.disconnect();
      resizeObserver.disconnect();
      terminalRef.current = null;
      terminal.dispose();
    };
  }, []);

  useImperativeHandle(
    ref,
    () => ({
      write: (...args) => {
        return terminalRef.current?.write(...args);
      },
      writeAsync: async (data) => {
        return new Promise((resolve) => {
          terminalRef.current?.write(data, resolve);
        });
      },
      writeln: (...args) => {
        return terminalRef.current?.writeln(...args);
      },
      writelnAsync: async (data) => {
        return new Promise((resolve) => {
          terminalRef.current?.writeln(data, resolve);
        });
      },
      clear: () => {
        terminalRef.current?.clear();
      },
      replace: (data: string) => {
        const terminal = terminalRef.current;
        terminal?.write(`\x1bc${data}`);
      },
      terminalRef,
    }),
    []
  );

  return (
    <div
      className={clsx(
        'p-2 rounded-md w-full h-full overflow-hidden bg-background',
        className
      )}
      {...rest}
    >
      <div
        style={{
          width: '100%',
          height: '100%',
        }}
        ref={domRef}
      />
    </div>
  );
});

export default XTerm;
