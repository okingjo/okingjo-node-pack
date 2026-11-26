---
name: batch-prompt-files
description: Use when writing ComfyUI batch prompt files for structured-prompt-batch.
version: 1.0.0
license: MIT
---

# 写批量出图的 prompt 文件（structured-prompt-batch）

给 ComfyUI 节点 **Structured Prompt Batch**（本仓库）准备/扩充/整理批量 prompt 文件。
一个文件 = 一批任务，节点每次排队执行取一条，按组抽选、可断点续跑。

## 何时使用

- 用户给出角色 / 服装 / 场景 / 构图清单，要「批量出图」的文件
- 要把现有的逐行长 prompt 整理成有组、有默认值的结构化文件
- 要往已有文件里追加组或条目

## 1. 文件骨架（记住这个就够）

```json
{
  "defaults": {
    "positive_prefix": "highres, absurdres, masterpiece",
    "negative": "lowres, worst quality, jpeg artifacts, bad hands"
  },
  "groups": [
    {
      "name": "白裙舞台",
      "items": [
        "1girl, solo, robin \\(honkai: star rail\\), harmony dress, full body, stage lights",
        { "positive": "…cowboy shot, singing", "steps": 30, "size": "1024x1536" }
      ]
    }
  ]
}
```

- **`items` 里每个元素 = 一张图。** 字符串 = 只写 positive（其余继承 defaults）；
  对象 = 只写要覆盖的键。这就是「组内多条」的分隔方式，不是空行、不是特殊符号。
- 组与组的差别（服装/场景）放组级 `defaults`，单张图的差别（构图/动作/参数）放条目对象。
- 所有字段都可省；`steps` / `width` / `height` 不写时节点输出 `-1`（= 未指定）。

## 2. 字段

| 键 | 说明 |
|---|---|
| `positive` / `pos` / `prompt` | 正向，**替换**继承值 |
| `negative` / `neg` | 反向，同上 |
| `positive_prefix` / `positive_suffix` | 显式拼接（统一画质词用这个） |
| `negative_prefix` / `negative_suffix` | 同上 |
| `steps` | 步数（数字） |
| `width` / `height` | 分辨率（数字，成对出现） |
| `size` | `"1024x1536"` 字符串，自动拆 |
| `seed` | 只进 `meta`，不单独输出 |
| 其它任意键（如 `lora`、`note`） | 进 `meta.extra`，不影响出图 |

优先级：**条目 > 组 defaults > 文件 defaults**。文件后缀随意（`.json` `.txt` 都按 JSON 解析）。

## 3. 硬规则（写错就废）

1. **positive / negative 里绝不能出现英文双引号 `"`** —— 它是 JSON 结构符，节点救不了。改用 `'…'` 或不用引号。
2. **角色/作品 tag 的括号写成 `\\(` `\\)`**：`robin \\(honkai: star rail\\)`。
   文件里写成 `\(` 节点也能自动修正，但双反斜杠是标准写法。
3. 一个条目的多段内容用 **JSON 内换行 `\n`** 放进同一个字符串，不要拆成多个 items。
4. 不要有空 positive 的条目；不要在同一组里写两条一模一样的 prompt。
5. 组名唯一、短、可读（中文可以），会出现在进度条、文件名、输出目录上。
6. 数字要写数字（`30` 不是 `"30"`），`width` 和 `height` 要么都写要么都不写。

## 4. 写 prompt 的风格约定

- 英文小写、逗号 + 空格分隔；不要句号、不要自然语言句子。
- 顺序：`质量词(前缀) → 人数/角色 → 服装配饰 → 构图(view) → 动作/表情 → 环境/光 → 统一后缀`。
- 构图要在组内轮换（`full body` / `cowboy shot` / `upper body` / `from side`），否则一组图会长得一样。
- 每组 4–12 张较合理；超过 20 张考虑拆组。
- 角色基础 tag（发色、瞳色、标志性配饰）放组级或前缀，只在条目里写变化的部分。

## 5. 工作流

1. **确认需求**：角色/作品、要哪些组（服装或场景）、每组几张、是否固定分辨率/步数、统一负面词。
   需求缺失时先问一句，不要凭空假设分辨率或步数。
2. **定组结构**：按「服装」或「场景」分组，每组一个可读名。
3. **写文件**：先写 `defaults`（画质前缀 + 负面词），再逐组写 `items`。
4. **自检**（必做）：
   ```bash
   python3 tools/validate.py 你的文件.json
   ```
   要求：解析成功、0 条 warning、组数/张数和需求一致。
5. **回报**：文件路径、组名与每组张数、总张数、哪些字段没指定（会走 `-1`）、以及建议的节点参数
   （`groups`、`resume=续跑`、`on_end=停止`）。

## 6. 交付前检查清单

- [ ] `tools/validate.py` 解析通过且无 warning
- [ ] 组数、每组张数与需求一致（总数报给用户）
- [ ] 每条都有 positive；negative 不为空（可用 defaults 统一）
- [ ] 括号已转义；全文没有英文双引号出现在 prompt 里
- [ ] 分辨率/步数要么成对写、要么统一省略
- [ ] 组名唯一；文件名与内容主题对得上

## 7. 参考

- 完整格式说明与本仓库节点参数：见仓库 `README.md`
- 可直接改的骨架：`templates/character-groups.json`
- 最小可跑示例：`tests/fixtures/sample_relaxed.txt`（含注释、尾逗号、未转义括号）