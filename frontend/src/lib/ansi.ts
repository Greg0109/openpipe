// Minimal SGR parser: colours (16 / 256 / truecolor), bold, dim, italic, underline, strike, inverse.

export interface AnsiStyle {
  fg?: string;
  bg?: string;
  bold?: boolean;
  dim?: boolean;
  italic?: boolean;
  underline?: boolean;
  strike?: boolean;
  inverse?: boolean;
}

export type AnsiSegment = AnsiStyle & { text: string };

// biome-ignore lint/suspicious/noControlCharactersInRegex: matching ESC is the point
const SGR = /\x1b\[([0-9;:]*)m/g;
// biome-ignore lint/suspicious/noControlCharactersInRegex: matching ESC is the point
const OTHER_ESC = /\x1b\[[0-9;?]*[A-HJKSTfhlsu]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)/g;

const ansiVar = (n: number) => `var(--ansi-${n})`;

function color256(n: number): string | undefined {
  if (n < 16) return ansiVar(n);
  if (n >= 232) {
    const v = 8 + (n - 232) * 10;
    return `rgb(${v},${v},${v})`;
  }
  if (n >= 16) {
    const i = n - 16;
    const level = (x: number) => (x === 0 ? 0 : 55 + x * 40);
    return `rgb(${level(Math.floor(i / 36))},${level(Math.floor(i / 6) % 6)},${level(i % 6)})`;
  }
  return undefined;
}

function apply(style: AnsiStyle, codes: number[]): AnsiStyle {
  let s = { ...style };
  for (let i = 0; i < codes.length; i++) {
    const c = codes[i];
    if (c === 0) s = {};
    else if (c === 1) s.bold = true;
    else if (c === 2) s.dim = true;
    else if (c === 3) s.italic = true;
    else if (c === 4) s.underline = true;
    else if (c === 7) s.inverse = true;
    else if (c === 9) s.strike = true;
    else if (c === 22) {
      s.bold = false;
      s.dim = false;
    } else if (c === 23) s.italic = false;
    else if (c === 24) s.underline = false;
    else if (c === 27) s.inverse = false;
    else if (c === 29) s.strike = false;
    else if (c >= 30 && c <= 37) s.fg = ansiVar(c - 30);
    else if (c >= 90 && c <= 97) s.fg = ansiVar(c - 90 + 8);
    else if (c >= 40 && c <= 47) s.bg = ansiVar(c - 40);
    else if (c >= 100 && c <= 107) s.bg = ansiVar(c - 100 + 8);
    else if (c === 39) s.fg = undefined;
    else if (c === 49) s.bg = undefined;
    else if (c === 38 || c === 48) {
      const key = c === 38 ? "fg" : "bg";
      if (codes[i + 1] === 5) {
        s[key] = color256(codes[i + 2] ?? 0);
        i += 2;
      } else if (codes[i + 1] === 2) {
        s[key] = `rgb(${codes[i + 2] ?? 0},${codes[i + 3] ?? 0},${codes[i + 4] ?? 0})`;
        i += 4;
      }
    }
  }
  return s;
}

function parseCodes(raw: string): number[] {
  if (raw === "") return [0];
  return raw.split(/[;:]/).map((p) => Number.parseInt(p || "0", 10));
}

/** Split `text` into styled segments, starting from `initial` (the style carried over from earlier lines). */
export function parseAnsi(text: string, initial: AnsiStyle = {}): AnsiSegment[] {
  const clean = text.replace(OTHER_ESC, "");
  const out: AnsiSegment[] = [];
  let style = initial;
  let last = 0;
  SGR.lastIndex = 0;
  for (let m = SGR.exec(clean); m; m = SGR.exec(clean)) {
    if (m.index > last) out.push({ ...style, text: clean.slice(last, m.index) });
    style = apply(style, parseCodes(m[1]));
    last = SGR.lastIndex;
  }
  if (last < clean.length || out.length === 0) out.push({ ...style, text: clean.slice(last) });
  return out;
}

/** The style in effect after `text`, used to carry colours across virtualised rows. */
export function endStyle(text: string, initial: AnsiStyle = {}): AnsiStyle {
  let style = initial;
  SGR.lastIndex = 0;
  for (let m = SGR.exec(text); m; m = SGR.exec(text)) style = apply(style, parseCodes(m[1]));
  return style;
}

export function stripAnsi(text: string): string {
  return text.replace(OTHER_ESC, "").replace(SGR, "");
}
