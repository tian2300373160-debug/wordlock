# wordlock

把字幕文案**锁死**在真实录音的词级时间戳上——确定性、零依赖、一个字都不改。

<p align="center">
  <code>git clone … &amp;&amp; pip install -e .</code>
</p>

## 它解决什么问题

配音已经录好了，文案也已经定稿了，但字幕时间轴不对：

- ASR 转写把 `65%` 写成 `百分之六十五`，把 `-200目` 写成 `负二百目`——逐字对比 CER 直接爆表，
  有些流水线就此把「文案校对失败」错判成「录音不合格」，白白重录一遍。
- 强行按 ASR 文本出字幕，就会出现 `回收率百分之六十五` 这种口语化字幕，
  和画面上定稿的 `回收率65%` 对不上，观众看着别扭。
- 按字数/字符数平均分配时长，遇到数字、英文、单位混排时字幕会明显提前或滞后。

`wordlock` 的做法是：**字幕文字永远来自你的定稿，只有时间来自 ASR**。
所以它给出的是结构性保证：

> 时间可能偏，文字不可能错。

## 安装

```bash
# 从源码安装（当前版本，尚未发布到 PyPI）
git clone https://github.com/tian2300373160-debug/wordlock.git
cd wordlock
python -m pip install -e ".[dev]"
```

零运行时依赖——不需要 ffmpeg、不需要模型、不需要联网。只有当你用 `--audio` 让它自己
探测时长或静音时，才需要一个 ffmpeg 可执行文件（先在 `PATH` 里找，再找常见安装目录，
最后用 `WORDLOCK_FFMPEG` 环境变量显式覆盖）。

## 三十秒上手

```python
from wordlock import align_lines, to_srt

# 1. 定稿文案：每行就是将来的一条字幕
lines = [
    "给矿粒度负200目占80%",
    "药剂用量300到500克每吨",
    "浓度控制在1.5毫米左右",
    "回收率65%已经不错了",
]

# 2. ASR 词级时间戳（任何形状，见下文）
words = [
    {"w": "给", "st": 0.17, "et": 0.31},
    {"w": "矿", "st": 0.31, "et": 0.45},
    # ...
]

# 3. 对齐
result = align_lines(lines, words, total_duration=8.24, strict=True)

print(result.cer)         # 0.0    文案与录音在 token 级一致
print(result.coverage)    # 1.0    每个可锚定 token 都找到了时间
print(to_srt(result.subs))
```

```
1
00:00:00,170 --> 00:00:01,890
给矿粒度负200目占80%

2
00:00:02,470 --> 00:00:04,390
药剂用量300到500克每吨
```

注意字幕里保留的是定稿的 `负200目占80%`，而不是 ASR 的 `负二百目占百分之八十`。

## 核心设计

### 1. 文字不改写，只借时间

`align_lines` 从不修改 `lines`。它做的是：把定稿和转写都切成 token 流，
用 `difflib` 求出两者的对应关系，再把 token 的时间反推回每行字幕的起止。
因此 `cer` 衡量的是**定稿与录音是否一致**，而不是「字幕有没有被改对」。

### 2. 两级对齐：先锚内容字，再回填数字

中文口播里数字写法必然分叉：

| 定稿 | 读出来 |
| --- | --- |
| `80%` | 百分之八十 |
| `-200目` | 负二百目 |
| `1.5m` | 一点五米 |
| `2026年` | 二零二六年 |
| `1200r/min` | 一千二百转每分钟 |

直接逐字 diff 会把这一整段判成「不一致」，进而误报文案漂移。所以 wordlock 先用
**可锚定 token**（剔掉数字和 `十百千万亿点` 这些计数字）做序列对齐，建立
`全局 token 位置 → 全局词位置` 的锚点，再按每行的 token 偏移量回填首词/末词。

### 3. `replace` 不算匹配

`difflib` 的 `replace` 区块是**替换**，不是匹配。早期版本把它算进命中，
于是两段毫不相干的句子能报出 100% 覆盖率——那正是这个库要拦住的错误。
现在默认只认 `equal` 区块，测试里有永久回归守卫。

### 4. 只有 `equal` 才计入覆盖率

`strict=True` 时，若定稿与转写的差异超过 `max_cer`，抛 `AlignmentError`。
建议在 CI 或视频流水线的 gate 阶段打开，让「文案和录音不一致」在出片前就炸掉，
而不是等到观众发现字幕对不上嘴。

### 5. 确定性

同输入必同输出：无随机、无时间依赖、无网络、无模型。适合放进 CI 当回归基线。

## CLI

```bash
# 只校验文案与录音在 token 级是否一致（不出字幕，适合做 gate）
wordlock check --script script.txt --asr asr.json --max-cer 0.02

# 出字幕
wordlock align --script script.txt --asr asr.json --audio voice.wav \
               --out subs.srt --strict --max-cer 0.02

# 切镜规划：在停顿里下刀，同时遵守镜头长度策略
wordlock cuts --script script.txt --asr asr.json --audio voice.wav \
              --out cuts.json --min-shot 2.05 --max-shot 3.90 --ideal-shot 3.0
```

`wordlock align` 用 `--format srt|vtt|ass` 指定格式（缺省按 `--out` 后缀推断），
`--duration` 可直接给时长、跳过探测，`--replacements` 传入额外字符等价表
（JSON 字典）。`wordlock cuts` 的 `--topic` 接受话题词表 JSON，用来允许在话题切换处
短于 `--min-shot` 下刀；`--no-silence` 关闭静音吸附。

## 适配你的 ASR

`adapters` 只做数据整形，不 import 任何 ASR 包：

```python
from wordlock import words_from_records, words_from_whisper

# 任意 list[dict]，字段名自己指定
words = words_from_records(rows, word_key="text", start_key="begin", end_key="end")

# faster-whisper / openai-whisper 的 segments
words = words_from_whisper(segments)
```

也可以直接把原始 dict 传给 `align_lines(words=...)` 并覆盖 `word_key` /
`start_key` / `end_key`——`{"text": "甲", "begin": 0.0, "end": 0.3}` 这种形状
开箱即用，有测试覆盖。

## 切镜规划

```python
from wordlock import plan_cuts, ShotPolicy

plan = plan_cuts(
    result.subs,
    total_duration,
    silences=[(2.0, 2.4), (4.4, 4.6)],   # 可选，来自 detect_silences()
    lexicon={"centrifuge": ["离心机"], "shaker": ["摇床"]},
    policy=ShotPolicy(min_seconds=2.0, max_seconds=6.0, ideal_seconds=4.0),
)
print(plan.cuts)        # 下刀时间点
print(plan.shot_count)
```

策略要点：

- 优先落在停顿里，避免切在字中间；
- 违反 `min/max_seconds` 有惩罚，偏离 `ideal_seconds` 有惩罚；
- 话题切换点（由 `lexicon` 识别）即使短于 `min_seconds` 也允许下刀——
  因为讲完离心机换摇床，观众需要视觉换点。

求解用动态规划，保证在给定策略下拿到全局最优，而不是贪心切。

## API 一览

| 名称 | 作用 |
| --- | --- |
| `tokenize(text)` / `canonical_tokens(text)` | 切成可比对的 token 流 |
| `normalize_text(text)` | 归一化（全半角、多音字容错等） |
| `align_lines(...)` | 定稿 + 词时间戳 → 字幕时间轴 |
| `AlignmentResult` | `.subs` `.texts` `.cer` `.coverage` `.interpolated` `.warnings` |
| `plan_cuts(...)` / `ShotPolicy` / `CutPlan` | 切镜点求解 |
| `detect_switches(...)` | 话题切换点识别 |
| `to_srt` / `to_vtt` / `to_ass` / `write_subtitles` | 字幕序列化 |
| `parse_silencedetect` / `detect_silences` | 静音检测（后者要 ffmpeg） |
| `probe_duration` / `find_binary` | 媒体探测与二进制解析 |
| `words_from_records` / `words_from_whisper` | ASR 结果整形 |

## 开发

```bash
python -m venv .venv
.venv/Scripts/pip install -e ".[dev]"     # Windows
.venv/bin/pip install -e ".[dev]"         # Linux / macOS
.venv/Scripts/python -m pytest
```

端到端示例（需要本地 TTS / ASR，非必需）：

```bash
wordlock align --script examples/demo/script.txt \
               --asr examples/demo/asr.json \
               --audio examples/demo/voice.wav \
               --out examples/demo/subs.srt --strict
```

## 已知边界

- 只处理「一行文案 = 一条字幕」的映射，不做长句自动折行（折行应由排版层决定）。
- 话题切换依赖调用方提供 `lexicon`，不做语义理解。
- 静音检测依赖 ffmpeg 的 `silencedetect` 输出格式。
- 数字读法规则覆盖常见口语场景（百分数、小数、负号、单位、位值/逐位分流），
  非常规读法可用 `replacements` 覆盖。

## License

MIT