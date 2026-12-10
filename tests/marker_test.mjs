/**
 * 行首标记改写的回归测试（v1.13.0）
 *
 * web/draftbench_marker.js 是纯函数模块，这里直接用 node 跑：
 *   node tests/marker_test.mjs
 *
 * 注意：ComfyUI 会把 web/ 下每个 js 当扩展加载，那个文件里没有 package.json，
 * 所以这里不直接 import（会被当成 CommonJS），改为读源码后用 data: URL 载入 ESM。
 */

import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const source = fs.readFileSync(path.join(here, "..", "web", "draftbench_marker.js"), "utf8");
const mod = await import("data:text/javascript;base64," + Buffer.from(source, "utf8").toString("base64"));

const { caretLine, parseMarkers, patchLineText, patchTextLine } = mod;

const fonts = ["微软雅黑", "微软雅黑 粗体", "黑体", "宋体"];
let passed = 0;
const failures = [];

function eq(actual, expected, label) {
  if (JSON.stringify(actual) === JSON.stringify(expected)) {
    passed += 1;
    return;
  }
  failures.push(`${label}\n    实际 ${JSON.stringify(actual)}\n    期望 ${JSON.stringify(expected)}`);
}

// 行首没有标记 → 补一个
let r = patchLineText("春日限定", "color", "#C43E30", fonts);
eq(r.text, "[色=#C43E30] 春日限定", "补色标记");
eq(r.delta, r.text.length - 4, "delta 与字数一致");

// 同类项只改值，不叠加
eq(patchLineText(r.text, "color", "#FFFFFF", fonts).text, "[色=#FFFFFF] 春日限定", "改色不重复");

// 不同项追加进同一个方括号
eq(patchLineText("[色=#FFFFFF] 春日限定", "font", "黑体", fonts).text,
  "[色=#FFFFFF 字体=黑体] 春日限定", "追加字体");

// 字体名带空格要加引号
eq(patchLineText("文案", "font", "微软雅黑 粗体", fonts).text, '[字体="微软雅黑 粗体"] 文案', "带空格字体加引号");

// 简写里的裸值原地替换
eq(patchLineText("[48 #C43E30 右] 文案", "color", "#00FF00", fonts).text, "[48 色=#00FF00 右] 文案", "简写裸值替换");

// 删除单项 / 删空整段
eq(patchLineText("[字体=黑体 色=#FFF] 文案", "font", null, fonts).text, "[色=#FFF] 文案", "删字体");
eq(patchLineText("[字体=黑体] 文案", "font", null, fonts).text, "文案", "删空后去掉方括号");

// 正文里的方括号不能被吃
eq(patchLineText("[新品] 春日限定", "color", "#C43E30", fonts).text,
  "[色=#C43E30] [新品] 春日限定", "正文方括号当正文");

// 多行只动目标行
const p = patchTextLine("第一行\n第二行\n第三行", 1, "font", "黑体", fonts);
eq(p.text, "第一行\n[字体=黑体] 第二行\n第三行", "只改第二行");
eq(p.lineStart, 4, "lineStart 是第二行偏移");

// 光标 → 行号
eq(caretLine("a\nbb\nccc", 0), 0, "首行");
eq(caretLine("a\nbb\nccc", 3), 1, "第二行");
eq(caretLine("a\nbb\n\nccc", 5), null, "空行不处理");

// 字号写成带 px 的形式（v1.14.0），读回时数值不变
eq(patchLineText("文案", "size", "48", fonts).text, "[字号=48px] 文案", "字号带 px");
eq(patchLineText("[字号=48px] 文案", "size", "60", fonts).text, "[字号=60px] 文案", "改字号仍带 px");

// 读一行已有的标记
eq(parseMarkers("[色=#C43E30 字体=黑体 字号=32px 对齐=右] 文案", fonts),
  { color: "#C43E30", font: "黑体", size: 32, align: "右" }, "parseMarkers 键值");
eq(parseMarkers("[48 #C43E30 右] 文案", fonts), { size: 48, color: "#C43E30", align: "右" }, "parseMarkers 简写");
eq(parseMarkers("没有标记的一行", fonts), {}, "parseMarkers 无标记");
eq(parseMarkers("[新品] 春日限定", fonts), {}, "parseMarkers 正文方括号");

// 与 Python 侧 parse_line 必须认同一套写法（见 tests/smoke_test.py::check_text_markers）
for (const line of [
  patchLineText("春日限定", "color", "#C43E30", fonts).text,
  patchLineText("文案", "font", "黑体", fonts).text,
  patchLineText("文案", "font", "微软雅黑 粗体", fonts).text,
  patchLineText("文案", "size", "48", fonts).text,
]) {
  if (!line.startsWith("[")) failures.push(`生成的标记行异常：${line}`);
}

if (failures.length) {
  console.error(`前端标记测试失败 ${failures.length} 项（通过 ${passed}）：`);
  for (const f of failures) console.error("  - " + f);
  process.exit(1);
}
console.log(`前端标记测试通过 ${passed} 项`);