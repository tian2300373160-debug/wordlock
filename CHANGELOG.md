# Changelog

本项目遵循 [语义化版本](https://semver.org/lang/zh-CN/)，格式参考
[Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)。

## [0.1.0] — 2026-12-14

首个版本。从一条真实生产流水线里抽出的最小可用集：定稿字幕 + ASR 词级时间戳
→ 对齐好的字幕与切镜点。

### Added

- `tokenizer`：中文口播 token 化与归一化。覆盖数字读法（百分数、小数、负号、
  位值与逐位分流）、单位展开（`%` / `‰` / `目` / `g` / `m` / `m³` / `MPa` / `μm` 等）、
  多音字容错（`场→厂`、`沙金→砂金`、`仲/众→重`、`黏→粘`、`较→校`），
  以及口语吞字（`每吨` 读作 `吨`）。
- `align`：两级对齐。先用可锚定 token 建立 token→word 锚点，再按行偏移量回填
  首词/末词，因此数字写法分叉不会污染对齐。字幕文本永不改写，
  `cer` 反映的是定稿与录音的一致性。
- `cutpoints`：动态规划求切镜点，支持停顿吸附、镜头长度策略、
  话题切换处允许短于最短镜头。求解不可行时按比例放宽窗口重试，而不是静默给坏结果。
- `formats`：SRT / WebVTT / ASS 序列化（VTT 恒带小时位）。
- `silence`：`ffmpeg silencedetect` 输出解析，与 subprocess 解耦，可离线测试。
- `media`：ffmpeg 探测，按 `PATH` → 常见安装根 → 环境变量覆盖的顺序查找，
  不写死任何单机路径。
- `adapters`：ASR 结果整形（通用 records / whisper segments），不 import 任何 ASR 包。
- `cli`：`check` / `align` / `cuts` 三个子命令。

### Fixed

- `difflib` 的 `replace` 区块不再计入匹配。此前它被当作命中，导致两段毫不相干的
  句子能报出 100% 覆盖率——正是本库要拦住的情形。已加永久回归测试。
- 跨词吞字：ASR 把 `每` 和 `吨` 切成两个词时，按词逐个归一化会漏掉吞字规则。
  现在先展平整条词流再丢弃，保住 100% 覆盖率。
- 覆盖率分母只统计可锚定 token，避免数字写法差异把覆盖率拉低到 0.82 这类假警报。
- `strict` 模式的覆盖率门限不再用真值判断，覆盖率真为 0 时也会正确抛错。
- 行时长不足时改为把后一行往后推，而不是把前一行压成零长度。

[0.1.0]: https://github.com/tian2300373160-debug/wordlock/releases/tag/v0.1.0