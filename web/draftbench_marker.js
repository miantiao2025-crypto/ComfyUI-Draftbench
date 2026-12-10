/**
 * 行首标记的文本改写（v1.13.0）
 *
 * 只做纯字符串处理，不碰 DOM、不碰 ComfyUI，方便单独用 node 跑一跑：
 * 「光标在哪一行 → 把这一行的标记补上 / 改掉」全靠 `patchLineText`。
 *
 * 标记语法与 Python 侧 `draftbench/text_layer.py::parse_line` 必须一致：
 * 行首 `[字号=48 色=#C43E30 字体=黑体 对齐=右] 正文`，也认 `[48 #C43E30 右]` 简写。
 */

export const KEY_ALIASES = {
  字号: "size",
  size: "size",
  色: "color",
  颜色: "color",
  color: "color",
  字体: "font",
  font: "font",
  对齐: "align",
  align: "align",
  行距: "gap",
  gap: "gap",
};

export const KEY_LABELS = {
  size: "字号",
  color: "色",
  font: "字体",
  align: "对齐",
  gap: "行距",
};

export const ALIGNS = ["左上", "上", "右上", "左", "居中", "右", "左下", "下", "右下"];

const HEX_RE = /^#?[0-9a-fA-F]{3}([0-9a-fA-F]{3})?$/;
// 引号包起来的整段算一个 token（字体名可能带空格）
const TOKEN_RE = /[^\s"=]+="[^"]*"|"[^"]*"|[^\s"]+/g;
const MARK_RE = /^\s*\[([^\[\]\n]{1,60})\]\s*/;

export function splitLines(text) {
  const source = String(text ?? "");
  const lines = [];
  let start = 0;
  for (let i = 0; i <= source.length; i += 1) {
    if (i === source.length || source[i] === "\n") {
      lines.push({ text: source.slice(start, i), start, end: i });
      start = i + 1;
    }
  }
  return lines;
}

function tokenize(marks) {
  const found = String(marks ?? "")
    .replace(/，/g, " ")
    .split(",")
    .join(" ")
    .match(TOKEN_RE);
  return found ? found.slice() : [];
}

function stripQuotes(value) {
  const text = String(value ?? "").trim();
  if (text.length >= 2 && text[0] === text[text.length - 1] && (text[0] === '"' || text[0] === "'")) {
    return text.slice(1, -1).trim();
  }
  return text;
}

export function tokenKey(token, fonts = []) {
  const body = String(token ?? "").trim();
  if (!body) return null;
  const kv = body.match(/^([^=：:]+)[=：:](.+)$/);
  if (kv) {
    const raw = stripQuotes(kv[1]).toLowerCase();
    return KEY_ALIASES[raw] || KEY_ALIASES[stripQuotes(kv[1])] || null;
  }
  const bare = stripQuotes(body);
  if (/^\d+$/.test(bare)) return "size";
  if (HEX_RE.test(bare)) return "color";
  if (ALIGNS.includes(bare)) return "align";
  if (fonts.includes(bare)) return "font";
  return null;
}

export function quoteIfNeeded(value) {
  const text = String(value ?? "").trim();
  return /\s/.test(text) ? `"${text}"` : text;
}

/** 标记里的一项写成 `键=值`，字体名带空格时加引号；字号带 px 单位。 */
export function formatToken(key, value) {
  const label = KEY_LABELS[key] || key;
  const text = key === "size" ? `${String(value).replace(/px$/i, "")}px` : String(value);
  return `${label}=${quoteIfNeeded(text)}`;
}

/**
 * 读一行已有的标记 → `{size, color, font, align, gap}`（没有的项不出现）。
 *
 * 与 `patchLineText` 用同一套正则，给「本行字号 / 本行对齐」这类控件回显当前值。
 */
export function parseMarkers(lineText, fonts = []) {
  const line = String(lineText ?? "");
  const match = line.match(MARK_RE);
  const result = {};
  if (!match) return result;
  for (const token of tokenize(match[1])) {
    const key = tokenKey(token, fonts);
    if (!key) continue;
    const kv = token.match(/^([^=：:]+)[=：:](.+)$/);
    const value = stripQuotes(kv ? kv[2] : token);
    if (!value) continue;
    if (key === "size") {
      const num = parseInt(String(value).replace(/px$/i, ""), 10);
      if (!Number.isNaN(num)) result.size = num;
      continue;
    }
    result[key] = value;
  }
  return result;
}

/**
 * 把某一行改成「某一项 = 某值」。
 *
 * 返回 `{ text, delta }`：`text` 是新的整行（不含换行），`delta` 是这一行变长/变短的字数，
 * 调用方用它把光标挪回去。行首没有标记就补一个，已经有了就只改那一项，别的不动。
 */
export function patchLineText(lineText, key, value, fonts = []) {
  const line = String(lineText ?? "");
  const match = line.match(MARK_RE);
  const remove = value === null || value === undefined || value === "";
  const wanted = remove ? null : formatToken(key, value);

  if (!match) {
    if (remove) return { text: line, delta: 0, created: false };
    const text = `[${wanted}] ${line}`;
    return { text, delta: text.length - line.length, created: true };
  }

  const indent = line.slice(0, line.indexOf("["));
  const rest = line.slice(match[0].length);
  const tokens = tokenize(match[1]);
  // 方括号里一项都认不出来 → 这是正文（比如 `[新品] 春日限定`），当没有标记处理
  if (!tokens.some((token) => tokenKey(token, fonts))) {
    if (remove) return { text: line, delta: 0, created: false };
    const text = `[${wanted}] ${line}`;
    return { text, delta: text.length - line.length, created: true };
  }

  let replaced = false;
  const next = [];
  for (const token of tokens) {
    if (tokenKey(token, fonts) !== key) {
      next.push(token);
      continue;
    }
    replaced = true;
    if (!remove) next.push(wanted); // 同类项就地换掉，别的项原样留着
  }
  if (!remove && !replaced) next.push(wanted);

  if (!next.length) {
    const text = `${indent}${rest}`;
    return { text, delta: text.length - line.length, created: false };
  }

  const text = `${indent}[${next.join(" ")}] ${rest}`;
  return { text, delta: text.length - line.length, created: false };
}

/** 整段文本里第 index 行打上标记，返回 { text, lineStart, delta }。 */
export function patchTextLine(text, index, key, value, fonts = []) {
  const source = String(text ?? "");
  const lines = splitLines(source);
  if (index < 0 || index >= lines.length) return null;
  const target = lines[index];
  const res = patchLineText(target.text, key, value, fonts);
  if (res.text === target.text) return { text: source, lineStart: target.start, delta: 0 };
  return {
    text: source.slice(0, target.start) + res.text + source.slice(target.end),
    lineStart: target.start,
    delta: res.delta,
  };
}

/** 光标位置 → 行号；空行返回 null（空行没什么可设置的）。 */
export function caretLine(text, caret) {
  const source = String(text ?? "");
  const pos = Math.max(0, Math.min(source.length, Number(caret) || 0));
  const index = source.slice(0, pos).split("\n").length - 1;
  const lines = splitLines(source);
  const line = lines[index];
  if (!line || !line.text.trim()) return null;
  return index;
}