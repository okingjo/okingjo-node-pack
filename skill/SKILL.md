---
name: batch-prompt-files
description: Use when writing ComfyUI batch prompt files for okingjo-node-pack.
version: 1.1.0
license: MIT
---

# 写批量出图的 prompt 文件（okingjo-node-pack / Structured Prompt Batch）

节点：`OKP_StructuredPromptBatch`（分类 `OKP/prompt`，仓库 https://github.com/okingjo/okingjo-node-pack ）。
一个文件 = 一批任务；节点每次排队执行取一条，按组抽选、断点续跑。

**两种文件都支持，按首字符自动判断：**
- 首字符是 `{` 或 `[` → **JSON**（组 / 条目 / 参数，见下文）
- 其它 → **纯文本逐行**：一行一条 prompt，空行跳过，全部归到一组（组名 = 文件名去后缀）
  这种没有 negative/steps/分辨率，输出 `-1` / 空串；用户说「用我之前那种 txt」时就用它。

## When to Use / 何时使用

- 用户给出角色 / 服装 / 场景 / 构图清单，要「批量出图」的文件
- 要把一堆逐行长 prompt 整理成有组、有默认值的结构化文件
- 要往已有文件里追加组或条目

## 文件骨架

```json
{
  "defaults": {
    "positive_prefix": "highres, absurdres, masterpiece",
    "negative": "lowres, worst quality, jpeg artifacts, bad hands"
  },
  "groups": [
    {
      "name": "white dress stage",
      "items": [
        "1girl, solo, robin \\(honkai: star rail\\), harmony dress, full body, stage lights",
        { "positive": "…cowboy shot, singing", "steps": 30, "size": "1024x1536" }
      ]
    }
  ]
}
```

- **`items` 里每个元素 = 一张图。** 字符串 = 只写 positive（其余继承）；对象 = 只写要覆盖的键。
  组内多条的分隔靠数组，不靠空行、不需要任何特殊符号。
- 组间差别（服装/场景）放组级 `defaults`；单张差别（构图/动作/参数）放条目对象。
- 字段全可省；`steps` / `width` / `height` 省略时节点输出 `-1`（未指定）。

## 字段

| 键 | 说明 |
|---|---|
| `positive` / `pos` / `prompt` | 正向，**替换**继承值 |
| `negative` / `neg` | 反向，同上 |
| `positive_prefix` / `positive_suffix` | 显式拼接（统一画质词） |
| `negative_prefix` / `negative_suffix` | 同上 |
| `steps` / `width` / `height` | 数字 |
| `size` | `"1024x1536"` 自动拆 |
| `seed` | 只进 `meta` |
| 其它任意键 | 进 `meta.extra`，不影响出图 |

优先级：**条目 > 组 defaults > 文件 defaults**。后缀随意（`.json` `.txt` 都按 JSON 解析）。

## 硬规则

1. prompt 正文**不能出现英文双引号 `"`**（JSON 结构符，节点救不了）。用 `'…'` 或不用。
2. 角色/作品 tag 的括号写 `\\(` `\\)`：`robin \\(honkai: star rail\\)`。写成 `\(` 也容错，但双反斜杠是标准。
3. 一条目的多段内容用 `\n` 放进同一字符串，别拆成多个 items。
4. 不留空 positive；同组不写两条一模一样的 prompt。
5. 组名唯一且短（会出现在进度条、文件名、输出目录）。**节点 UI 全英文**，组名可以按用户语言写。
6. `width`/`height` 成对写或都不写。

## prompt 风格

- 英文小写、逗号+空格；不要句号或自然语言句。
- 顺序：`质量词 → 人数/角色 → 服装配饰 → 构图(view) → 动作/表情 → 环境/光 → 统一后缀`。
- 组内轮换构图（`full body` / `cowboy shot` / `upper body` / `from side`），否则一张脸重复。
- 每组 4–12 张；超过 20 张就拆组。

## 工作流

1. 确认：角色/作品、要哪些组、每组几张、是否固定分辨率/步数、统一负面词。缺参数就问，别乱猜分辨率。
2. 定组结构（按服装或场景），组名短而可读。
3. 写文件（骨架可改 `skill/templates/character-groups.json`）。
4. 自检（必做）：
   ```bash
   python3 tools/validate.py 你的文件.json
   ```
   要求：解析通过、0 warning、组数/张数与需求一致。
5. 交付：文件放进 ComfyUI 的 `input` 目录（节点只读得到挂载目录），并告诉用户节点怎么设：
   `file_path` 填文件名、勾选组、`start_from = beginning`（新的一批）/ `continue`（接着跑）、
   `on_end = stop`。

## 检查清单

- [ ] `validate.py` 通过、无 warning
- [ ] 组数 / 每组张数 / 总数与需求一致（总数报给用户）
- [ ] 每条都有 positive，negative 不为空
- [ ] 括号已转义；prompt 里没有英文双引号
- [ ] 分辨率/步数成对或统一省略
- [ ] 组名唯一

## 坑

- 校验脚本用 `python3` 即可（只 import `nodes.spb.parser`，不需要 ComfyUI 环境）。
- `start_from=beginning / custom` 只在「模式或编号变化」时跳转一次，之后照常向后推进；
  想重来要按面板上的 `Reset`。
- 队列在跑时别重启容器（会杀掉正在生成的图）；先看 `GET /queue`。
- 改文件内容后（同名）必须回节点点 `Read`：节点面板的勾选按**组名**保留，但计数/进度只在 Read 后刷新；
  内容变了节点按「新批次」处理，会从第 1 条重新开始（旧的排队任务仍用它们自己的那份内容）。
- 组名不要重复；重复时勾选按名字重映射会命中第一个同名组。