# structured-prompt-batch

ComfyUI 自定义节点：读一个**结构化 JSON 文件**，每次排队执行输出**一条** prompt（positive / negative /
steps / width / height），按组批量出图；游标自动落盘，容器重启也能接着跑。

A ComfyUI custom node that feeds **one structured prompt per queued run**: pick groups, get
`positive` / `negative` / `steps` / `width` / `height` out, with a resumable cursor.

![节点面板](docs/screenshot.png)

## 安装 / Install

```bash
cd ComfyUI/custom_nodes
git clone https://github.com/okingjo/comfyui-structured-prompt-batch.git
```

重启 ComfyUI，节点位于 Add Node → `prompt/batch` → `Structured Prompt Batch (按组批量)`。
无第三方依赖，用 ComfyUI 自带环境即可（测试于 ComfyUI 0.44 / Python 3.13）。

---

# 文件格式 / File format

**只有一种格式：JSON。文件后缀随意**（`.json` / `.txt` / `.yaml` 都按内容解析）。
格式是「宽松 JSON」：允许注释、尾逗号、未转义的 `\(`、省略最外层花括号。

## 1. 最小写法 / Minimal

```json
[
  "1girl, solo, robin \\(honkai: star rail\\), harmony dress, full body",
  {
    "positive": "1girl, solo, robin \\(honkai: star rail\\), cowboy shot",
    "steps": 30
  }
]
```

- **数组里每个元素 = 一张图。** 字符串 = 只写 positive；对象 = 想覆盖什么就写什么。
- 所有字段都可以不写。没写 `steps` / `width` / `height` 时输出 `-1`（= 未指定，下游自己给默认值）。

## 2. 完整写法 / With groups and defaults

```json
{
  "defaults": {
    "positive_prefix": "highres, absurdres",
    "negative": "lowres, worst quality, jpeg artifacts"
  },
  "groups": [
    {
      "name": "白裙舞台",
      "items": [
        "1girl, solo, robin \\(honkai: star rail\\), harmony dress, full body, stage lights",
        {
          "positive": "1girl, solo, robin \\(honkai: star rail\\), harmony dress, cowboy shot, singing",
          "steps": 30,
          "size": "1024x1536"
        }
      ]
    },
    {
      "name": "夏日海滩",
      "defaults": { "negative": "lowres, bad hands" },
      "items": [
        "1girl, solo, robin \\(honkai: star rail\\), summeretto bikini, beach, sunset",
        {
          "positive": "1girl, solo, robin \\(honkai: star rail\\), summeretto bikini, sitting, waves",
          "width": 832,
          "height": 1216,
          "seed": 12345
        }
      ]
    }
  ]
}
```

上例 = 3 张图 / 2 个组，生成顺序就是书写顺序。

## 3. 字段 / Fields

| 键 | 说明 |
|---|---|
| `positive` / `pos` / `prompt` | 正向提示词。**替换**继承来的值，不做拼接 |
| `negative` / `neg` | 反向提示词，同上 |
| `positive_prefix` / `positive_suffix` | 显式拼接：`前缀, 正文, 后缀` |
| `negative_prefix` / `negative_suffix` | 同上 |
| `steps` | 采样步数 |
| `width` / `height` | 分辨率 |
| `size` | `"1024x1536"` 字符串写法，自动拆成 width/height |
| `seed` | 只写入 `meta`，不单独输出 |
| 其它任意键 | 原样进 `meta.extra`（例如 `"lora": "styleA:0.8"`） |

取值优先级：**条目 > 组 `defaults` > 文件 `defaults`**。
`items` 里的元素可以是字符串（= positive）或对象（部分覆盖）。

## 4. 宽松 JSON 规则 / Relaxed JSON

解析器会依次尝试这些修正，全部实测通过：

| 你写的 | 结果 |
|---|---|
| 整行 `// 注释` 或 `# 注释` | 忽略（行内 `//` `#` 不动，避免误伤 prompt） |
| 尾逗号 `,` 后直接 `}` / `]` | 自动去掉 |
| `\(` `\)` 没写成 `\\(` | 自动补成合法转义，**输出仍是单个 `\(`** |
| 少写最外层 `{ }` | 自动补齐 |
| UTF-8 BOM / CRLF 换行 | 正常读取 |
| 真的写坏了 | 报 `JSON 解析失败：…（第 N 行第 M 列）`，节点输出空值并继续，不中断队列 |

⚠️ **唯一不能救的**：prompt 正文里出现英文双引号 `"`。它是 JSON 结构符，请用中文引号或干脆不用。

## 5. 给 AI 写文件的约定 / Rules for AI authors

- 一个 `items` 元素 = **一张图**，不要把同一个条目的多段内容拆成多个元素。
- 角色 tag 的括号写成 `\\(` `\\)`（如 `robin \\(honkai: star rail\\)`）；节点容错会补，但写对更保险。
- tag 用英文小写、逗号 + 空格分隔；长 prompt 在字符串里用 `\n` 分段（DiT 模型友好）。
- 组名唯一且可读（会出现在进度、文件名、输出目录上）。
- 组内条目顺序 = 生成顺序（默认 `order=顺序`）。
- 写完后 `python3 tools/validate.py <file>` 自检：打印每个组的条数、每条的 steps/size 摘要。
- 仓库里 `skill/SKILL.md` 是给 AI 的完整作业指导（含模板与检查清单）。

---

# 节点 / Node

| 参数 | 作用 |
|---|---|
| `file_path` | 绝对路径，或 ComfyUI `input` 目录下的相对路径 |
| `groups` | `all` / `1,3` / `-2`（排除第 2 组）/ 组名（支持子串）；点『读取』后可勾选 |
| `label` | 状态槽位名，留空 = 文件名。不同槽位各自记游标 |
| `resume` | `续跑` = 接着上次；`从头` = 本次从第 1 条开始 |
| `order` | `顺序` / `组内打乱` / `全局打乱`（用 `seed` 复现） |
| `on_end` | `停止`（输出空并亮完成）/ `循环` / `停在最后一条` |
| `seed` | 打乱用 |

| 输出 | 类型 | 说明 |
|---|---|---|
| `positive` | STRING | 拼好前后缀的正向 |
| `negative` | STRING | 拼好的反向，可能为空 |
| `steps` `width` `height` | INT | 未指定 = `-1` |
| `meta` | STRING | JSON：`file/slot/group/group_index/item_index/group_total/index/total/groups/extra` |
| `index` `total` | INT | 当前第几条（1 起）/ 已选组的总条数，接 Image Saver 做编号 |
| `group_name` | STRING | 可直接当输出子目录名 |

界面：`读取` 列组 + 勾选框、`↻ 刷新`、`↺ 回退一格`、`重置`；进度条实时显示
`已跑 3 / 4 · 夏日海滩 1/2`，跑完变绿。（后端 `send_sync` 推送 + 2.5s 轮询 `/spb/state` 兜底。）

# 断点续跑 / Resume

状态写在 `state/<label>.json`：文件路径、勾选的组、游标、以及**内容锚点**（`positive+negative` 的哈希）。

- 容器 / ComfyUI 重启 → 从上次的下一条继续
- 文件被改（插入 / 删除 / 挪动条目）→ 用内容锚点找回位置，不会错位
- 换了文件或改了勾选 → 自动从第 1 条开始

# HTTP 接口 / Routes

| 路由 | 用途 |
|---|---|
| `GET /spb/read?path=` | 解析文件，返回组列表 + 总条数 |
| `GET /spb/state?label=` | 读某槽位状态 |
| `GET /spb/reset?label=` / `GET /spb/back?label=` | 归零 / 回退一格 |
| `GET /spb/files` | 列 `input` 目录里的 json/txt |
| `GET /spb/debug` | 状态目录与文件列表（排查用） |

# 测试 / Tests

```bash
# 解析器（容器内用 ComfyUI 自己的解释器，注意不是 python3）
docker exec comfyui-cu130 bash -lc "cd /root/ComfyUI/custom_nodes/structured-prompt-batch && /usr/bin/python3.13 tests/test_parser.py"

# 端到端（宿主机，ComfyUI 在 8188 且队列空闲）
python3 tests/test_server.py

# 断点续跑（a → 重启容器 → b）
python3 tests/test_restart.py a && docker restart comfyui-cu130 && python3 tests/test_restart.py b

# 文件改动后的锚点重定位
python3 tests/test_restart.py edit

# 任意文件自检（不依赖 ComfyUI）
python3 tools/validate.py tests/fixtures/sample_relaxed.txt
```

实测：解析器 20 项、端到端 21 项、重启续跑与锚点重定位全部通过（ComfyUI 0.44.0）。

# 已知边界 / Limits

- **`-1` 是"未指定"哨兵**：不要把 `steps/width/height` 直接接给要求正数的输入而不判断。
- **节点无法终止队列**：`on_end=停止` 时输出空串，剩下的排队会空跑（ComfyUI 限制）。
- **执行失败 / 中断后游标已前进一格**：用界面 `↺ 回退` 或 `重置`。
- `resume=从头` 的意思是"每次排队都从第 1 条开始"（等于不用游标）。
- prompt 正文别用英文双引号 `"`。

# 目录 / Layout

```
.
├── __init__.py            # 注册节点 + WEB_DIRECTORY
├── spb_parser.py          # 宽松 JSON 解析 / 归一化 / 选组
├── spb_node.py            # 节点 + 状态 + HTTP 路由
├── web/spb_ui.js          # 组勾选 / 进度条 / 按钮
├── tools/validate.py      # 独立自检脚本
├── skill/                 # 给 AI 用的 skill：直接写批量 prompt 文件
├── tests/                 # 解析器 / 端到端 / 断点续跑
└── state/                 # 运行时游标（不入库）
```

# License

MIT