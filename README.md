# HyperMesh API MCP Server

基于 [Model Context Protocol (MCP)](https://modelcontextprotocol.io/) 的 HyperMesh Tcl 命令文档智能搜索服务。让 AI 助手能够直接搜索和查询 HyperMesh Tcl 命令文档，辅助编写 HyperMesh 脚本。

## 项目介绍

HyperMesh 是 Altair 旗下的有限元前处理软件，其 Tcl 命令体系包含 **4294 个命令**，分布在 GUI 命令、修改命令、查询命令等类别中。面对如此庞大的命令体系，开发者往往难以快速找到所需的命令及其参数。

本项目将 HyperMesh Tcl 命令文档构建为结构化索引，并通过 MCP 协议暴露给 AI 助手，使其能够：

- 理解用户的自然语言意图（中英文均可）
- 精准定位对应的 HyperMesh Tcl 命令
- 返回命令语法、参数说明、选项和代码示例

### 覆盖的类别

| 类别 | 说明 | 命令数 |
|------|------|--------|
| `tcl_gui` | Tcl GUI 命令（操作 HyperMesh GUI 控件） | 933 |
| `tcl_modify` | Tcl Modify 命令（修改 HyperMesh 数据库） | 3358 |
| `tcl_query` | Tcl Query 命令（查询 HyperMesh 数据库） | 3 |

## 功能特性

### 三层搜索策略

```
用户查询 → Layer 1: 关键词匹配（命令名 + 中英文关键词索引）
              ↓ (结果不足)
         Layer 2: 模糊搜索（命令名 + 描述 + 语法）
              ↓ (结果不足)
         Layer 3: 参数/选项名匹配
```

1. **关键词匹配** — 基于预生成的中英文关键词索引，精确匹配最相关的命令
2. **模糊搜索** — 在命令名、描述和语法中进行子串匹配，补充关键词未覆盖的结果
3. **参数/选项匹配** — 在参数名和选项名中搜索，确保不遗漏

### 中英文双语支持

内置中英文关键词映射，支持用中文描述需求：

```
用户: "创建标记"  →  *createmark
用户: "createmark" →  *createmark
用户: "旋转模型"  →  hm_arcball
```

### 智能结果排序

- 命令名命中加分，匹配关键词越多排名越靠前
- 返回命令语法、类型、参数列表、选项列表和代码示例
- 支持按 `category` 和 `entity_type` 过滤

### 增强功能

| 功能 | 说明 |
|------|------|
| **命令关系图** | 从文档 "Related reference" 链接提取关联命令，查命令时顺带发现相关命令 |
| **废弃命令映射** | 解析 deprecated 页面，查询旧命令的替代方案（664 条映射） |
| **实体类型过滤** | 按 nodes/elements/comps 等实体类型过滤搜索 |
| **批量搜索** | 一次传入多个关键词，合并去重返回结果 |
| **代码模板生成** | 给定场景描述，自动组合命令生成 Tcl 脚本骨架 |
| **命令浏览** | 按字母范围浏览命令列表，探索未知命令 |
| **参数详情增强** | 提取参数类型、默认值、必需/可选标记 |
| **热门命令推荐** | 标注常用命令，帮助快速上手 |

## 安装教程

### 前置条件

- Python 3.10+
- Altair HyperMesh 2021 安装在本机（用于提供 HTML 帮助文档）

### 第一步：安装依赖

```bash
pip install -r requirements.txt
```

### 第二步：生成命令索引

索引脚本会解析 HyperMesh 本地 HTML 帮助文档，生成结构化索引：

```bash
# 使用默认路径（自动检测 Altair 安装路径）
python -m tools.generate_index

# 或指定文档路径
python -m tools.generate_index --docs "C:/Program Files/Altair/2021/help/hwdesktop/hwd/topics/reference/hm"

# 或指定输出路径
python -m tools.generate_index --output my_index.json
```

可通过环境变量 `HYPERMESH_DOCS_PATH` 指定文档路径：

```bash
set HYPERMESH_DOCS_PATH=C:\Program Files\Altair\2021\help\hwdesktop\hwd\topics\reference\hm
python -m tools.generate_index
```

### 第三步：启动 MCP 服务器

```bash
python -m tools.mcp_server
```

服务器通过 stdio 协议运行，等待 MCP 客户端连接。

## 使用示例

AI 助手可通过 MCP 工具搜索 HyperMesh 命令：

```
你: 帮我写一个获取所有单元ID的脚本
AI: [调用 search_hypermesh_command("获取单元ID")]
    → 找到 *createmark elements 1 "all"
    → 生成完整 Tcl 脚本
```

### 搜索工具参数

| 参数 | 类型 | 说明 |
|------|------|------|
| `query` | string | 搜索关键词，支持中英文 |
| `category` | string | 按类别过滤：`tcl_gui`、`tcl_modify`、`tcl_query` |
| `entity_type` | string | 按实体类型过滤：`nodes`、`elements`、`comps` 等 |
| `top_n` | int | 返回结果数量，默认 8 |

### 可用工具

| 工具 | 说明 |
|------|------|
| `search_hypermesh_command` | 关键词搜索 HyperMesh Tcl 命令文档（支持 category/entity_type 过滤） |
| `get_hypermesh_command` | 按命令名称获取完整文档 |
| `list_hypermesh_commands` | 列出所有命令，可按类别过滤 |
| `search_by_entity_type` | 按实体类型搜索命令（nodes/elements/comps 等） |
| `get_related_commands` | 获取命令的关联命令（命令关系图） |
| `get_deprecated_command` | 查询废弃命令及其替代方案 |
| `batch_search` | 批量搜索多个关键词，合并去重返回 |
| `generate_script_template` | 根据场景描述生成 Tcl 脚本模板 |
| `browse_commands` | 按字母范围浏览命令列表 |
| `get_popular_commands` | 获取常用/热门命令推荐 |
| `execute_tcl` | 在运行中的 HyperMesh 执行 Tcl 命令（TCP 连接） |
| `get_command_route` | 搜索验证过的命令路线（多命令组合序列） |
| `get_model_status` | 查询当前模型状态（节点/单元/组件数量等） |

## 技术架构

```
hypermesh-mcp/
├── tools/
│   ├── mcp_server.py           # MCP Server (FastMCP) + 三层搜索引擎 + 13 个工具
│   ├── parse_html.py           # DITA HTML 文档解析器
│   ├── generate_index.py        # 索引构建脚本
│   ├── hypermesh_index.json    # 预构建索引 (4294 命令 + 664 废弃映射)
│   ├── routes.json             # 验证过的命令路线库 (15 条路线)
│   ├── execute_client.py       # TCP 客户端 — 在 HyperMesh 中执行 Tcl
│   ├── hm_listener.tcl         # HyperMesh Tcl 监听器脚本
│   ├── verify.py               # 四阶段验证框架
│   ├── __init__.py
│   └── __main__.py             # 入口点
├── deploy.py                   # 一键部署脚本
├── pyproject.toml              # 包配置
├── requirements.txt            # 依赖
└── README.md
```

### 索引构建

索引通过以下流水线生成：

1. **HTML 解析** — 从 HyperMesh Oxygen WebHelp 文档中提取命令名、描述、语法、参数（含类型/默认值/必需可选）、选项、示例和相关命令链接
2. **分类标注** — 根据文件名前缀（`hm_` → GUI，`_` → Modify）自动分类
3. **实体类型检测** — 自动检测命令操作的实体类型（nodes/elements/comps 等）
4. **废弃命令解析** — 解析 deprecated 页面，提取旧命令 → 新命令映射
5. **关键词生成** — 为每个命令生成中英文搜索关键词
6. **输出索引** — 生成 `hypermesh_index.json`（4294 命令 + 664 废弃映射），供运行时搜索使用

### MCP 协议

本项目使用 [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) 的 FastMCP 框架，通过 stdio 协议与 MCP 客户端通信。

## 高级配置

### 自定义索引路径

可通过环境变量覆盖内置索引路径。编辑 MCP 配置：

```json
{
  "mcpServers": {
    "hypermesh-mcp": {
      "command": "python",
      "args": ["/path/to/tools/mcp_server.py"],
      "env": {
        "HYPERMESH_INDEX_PATH": "/path/to/custom_index.json"
      }
    }
  }
}
```

### 重新生成索引

如果 HyperMesh 版本更新，可重新生成索引：

```bash
python -m tools.generate_index --docs "C:/Program Files/Altair/2022/help/hwdesktop/hwd/topics/reference/hm"
```

## 一键部署

```bash
python deploy.py              # 完整部署（探测 + 依赖 + 配置）
python deploy.py --dry-run    # 只看探测结果
python deploy.py --verify     # 额外验证 MCP 服务器启动
```

deploy.py 会自动：
1. 检测 Python 版本和依赖（自动安装缺失的 mcp/bs4）
2. 探测 HyperMesh 安装路径（注册表 / 环境变量 / 目录扫描）
3. 生成 `mcp_config.json` 配置文件
4. 可选验证 MCP 服务器能否正常启动

## 验证框架

```bash
python tools/verify.py           # 全部四阶段（含 HyperMesh 交互）
python tools/verify.py --offline # 仅离线阶段（A/C/D）
python tools/verify.py --json    # JSON 输出
```

四阶段验证：
- **Phase A** — 离线：索引加载、搜索、按名查询、列表、浏览、路线
- **Phase B** — 交互：execute_tcl 连接 HyperMesh 执行命令
- **Phase C** — 实体：实体类型过滤、参数详情、相关链接
- **Phase D** — 批量：批量搜索、脚本模板、路线库

## 执行能力（Tcl 远程执行）

MCP 服务器可通过 TCP 在运行中的 HyperMesh 实例中执行 Tcl 命令。

**启用步骤：**
1. 在 HyperMesh 中打开 Tcl Console（View → Tcl Console）
2. 加载监听器脚本：
   ```tcl
   source "path/to/tools/hm_listener.tcl"
   ```
3. MCP 工具 `execute_tcl` 和 `get_model_status` 即可使用

**命令路线库：** `tools/routes.json` 包含 15 条验证过的命令路线，如"创建壳板"、"施加约束"、"创建材料"等，通过 `get_command_route` 工具搜索。

## 故障排查

### MCP 服务器不可见

1. 确认索引文件 `tools/hypermesh_index.json` 存在
2. 确认依赖已安装：`pip install -r requirements.txt`
3. 运行 `python -m tools.mcp_server` 检查是否有错误输出

### 搜索结果不理想

- 尝试使用更具体的关键词（如 `createmark` 而非 `mark`）
- 使用英文关键词通常比中文匹配更精确
- 使用 `get_hypermesh_command` 按命令名直接查询

## License

MIT

> AI生成
