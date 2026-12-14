# 贡献指南

## 环境准备

```bash
git clone https://github.com/tian2300373160-debug/wordlock.git
cd wordlock
python -m venv .venv
.venv/Scripts/pip install -e ".[dev]"     # Windows
.venv/bin/pip install -e ".[dev]"         # Linux / macOS
```

## 提交前必跑

```bash
python -m pytest          # 必须全绿
```

测试里有 `tests/test_readme_claims.py`，它会真的执行 README 里写的每一段代码和每一条
命令。**改行为就要同步改 README**，否则这个测试会失败——这是刻意的：文档和代码不许分叉。

## 设计红线

改动前请先读 README 的「核心设计」一节。以下几条不接受反向修改：

1. **字幕文本永不改写。** `align_lines` 只产出时间，不产出文字。任何"顺手修正"文案的
   改动都会被拒。
2. **`replace` 区块不算匹配。** `difflib` 的替换区间是差异，不是命中。把它算进覆盖率
   会让两段不相干的话报 100%，这正是这个库要拦的错误。已有回归测试守着。
3. **零运行时依赖。** 不 import 任何 ASR 包、不联网、不下载模型。ffmpeg 只在需要探测
   时长/静音时才用，且必须按 `PATH` → 常见安装根 → 环境变量覆盖的顺序查找。
4. **确定性。** 同输入必同输出。不引入随机数、时间戳、字典序不确定的迭代。
5. **不写死单机路径。** 任何绝对路径都要走 `find_binary` 或调用方传参。

## 提 PR

- 一个 PR 只解决一件事，附带能复现原问题的测试；
- 中文注释/英文 docstring 混排是本项目的既有风格，保持即可；
- 新增公开 API 要更新 README 的「API 一览」表和 `__init__.py` 的 `__all__`。

## 报 Bug

请给最小复现：定稿文案、ASR 词级时间戳（可直接贴 JSON）、期望的起止时间、实际得到的。
涉及时间问题的，附上音频时长；如果能给 3 行以内可跑代码最好。

## License

贡献即表示同意以 MIT 许可发布。