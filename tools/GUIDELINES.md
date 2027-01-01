# HyperMesh Tcl 编码规范

本文档是 LLM 生成 HyperMesh Tcl 脚本时的参考规范。使用 `get_tcl_guidelines` 工具可获取完整内容。

## 1. 命令命名规则

| 前缀 | 类型 | 示例 |
|------|------|------|
| `*` | Modify 命令（修改数据库） | `*createmark`, `*setvalue`, `*solidblock` |
| `hm_` | GUI 命令（操作界面） | `hm_arcball`, `hm_getmarkvalue`, `hm_entityinfo` |

- 用 `search_hypermesh_command` 搜索命令文档，确认语法和参数
- **不要凭记忆猜命令名**，先搜索确认

## 2. 实体类型（entity_type）

HyperMesh 中常见的实体类型字符串（用于 `*createmark` 第一参数）：

```
nodes, elements, comps, surfaces, solids, lines, points,
systems, materials, properties, marks, collectors,
spcs, loads, vectors, bolts, connectors, cards, templates,
models, parts, assemblies, interfaces, requests, outputs
```

## 3. 查询实体数量（已验证可用 ✅）

```tcl
# 查询节点数量
*createmark nodes 1 "all"
set node_count [llength [hm_getmark nodes 1]]

# 查询单元数量
*createmark elements 1 "all"
set elem_count [llength [hm_getmark elements 1]]

# 查询组件数量
*createmark comps 1 "all"
set comp_count [llength [hm_getmark comps 1]]

# 查询材料数量
*createmark materials 1 "all"
set mat_count [llength [hm_getmark materials 1]]

# 查询属性数量
*createmark properties 1 "all"
set prop_count [llength [hm_getmark properties 1]]

# 查询坐标系数量
*createmark systems 1 "all"
set sys_count [llength [hm_getmark systems 1]]
```

**注意：** 不要用 `hm_entityinfo entity nodes`（语法不对），用 `*createmark` + `llength [hm_getmark ...]`。

## 4. 查询实体详情（hm_entityinfo）

```tcl
# 按名称获取实体 ID
set comp_id [hm_entityinfo id comps "my_comp"]

# 获取实体名称
set name [hm_entityinfo name comps $comp_id]

# 获取实体颜色
set color [hm_entityinfo color comps $comp_id]

# 获取实体可见性
set visible [hm_entityinfo visible comps $comp_id]

# 获取实体样式
set style [hm_entityinfo style comps $comp_id]
```

## 5. 创建实体命令（存在但有前置要求 ⚠️）

以下创建命令**存在**，但需要前置条件：

### 创建组件

```tcl
# 前置：需要有效的 .hm 模型文件（hmbatch 模式下）
*createentity comps name="my_comp" color=5
```

### 创建材料

```tcl
# 前置：需要有效的 .hm 模型文件
*createentity mats name="steel_mat"
*setvalue mats id=<mat_id> E=2.1e9 nu=0.3 Rho=7800
```

### 创建属性

```tcl
# 前置：需要有效的 .hm 模型文件 + 已创建的材料
*createentity props name="shell_prop"
*setvalue props id=<prop_id> T=0.003 PID=<pid>
```

### 前置要求总结

| 操作 | 前置条件 | 无前置时表现 |
|------|----------|-------------|
| 创建组件 | 有效 .hm 模型文件 | 命令返回 1 但没创建 |
| 创建材料 | 有效 .hm 模型文件 | 命令返回 1 但没创建 |
| 创建属性 | 有效 .hm 模型文件 + 已创建材料 | 命令返回 1 但没创建 |
| 创建实体块 `*solidblock` | 当前组件已存在 | 返回 1 但什么都不建 |
| 查询实体数量 | 无（空模型也可） | ✅ 正常返回 0 |

**两种运行模式：**
- **hmbatch 批处理**：需要有效的 .hm 模型文件才能创建实体
- **hmopengl + TCP 监听器**：GUI 模式下可交互创建，不需要预置模型文件

## 6. 创建实体块（solidblock）

```tcl
# *solidblock 12个参数: x0 y0 z0 Lx 0 0 0 Ly 0 0 0 Lz
*solidblock 0 0 0 100 0 0 0 50 0 0 0 30
```

**前置：** 当前必须已存在组件，否则返回 1 但什么都不建。

## 7. 修改实体属性（已验证可用 ✅）

```tcl
# 修改现有材料属性
*setvalue mats id=1 Rho=1.1 STATUS=1

# 为组件设置材料
*setvalue comps mark=1 materialid=2

# 修改组件颜色
*setvalue comps id=1 color=5

# 为组件设置属性
*setvalue comps mark=1 propertyid=2
```

## 7.5 查询网格厚度（hm_getthickness）

```tcl
# 查询组件厚度
set thickness [hm_getthickness comps $comp_id]

# 查询单元厚度
set thickness [hm_getthickness elems $elem_id]

# 查询属性厚度
set thickness [hm_getthickness props $prop_id]
```

**批量从网格厚度创建属性：**

```tcl
# 对每个组件：获取厚度 → 创建 PSHELL 属性 → 分配
*createmark comps 1 "all"
set comp_list [hm_getmark comps 1]
foreach comp_id $comp_list {
    *createmark elements 1 "by comp" $comp_id
    set elem_list [hm_getmark elements 1]
    if {[llength $elem_list] > 0} {
        set thickness [hm_getthickness elems [lindex $elem_list 0]]
        *createentity props name="prop_$comp_id"
        *setvalue props id=[hm_entityinfo id props "prop_$comp_id"] T=$thickness PID=1
        *setvalue comps id=$comp_id propertyid=[hm_entityinfo id props "prop_$comp_id"]
    }
}
```

**自动计算中面厚度：**

```tcl
# *compute_midmesh_thickness 自动从网格计算厚度并创建属性
*compute_midmesh_thickness elements 1 elements 1 1 0 \
    CardImage="PSHELL" NewPropertyPrefix="auto_prop" \
    ThicknessOutputOption=Property
```

## 8. 组件重命名和着色

```tcl
# 重命名组件
*renamecollector comps "old_name" "new_name"

# 按 ID 重命名
*renamecollectorbyid comps "prefix"

# 自动着色（将灰色组件着色）
*autocolor comps

# 手动着色
*colormark comps 1 5
```

## 9. 网格划分命令

### 面网格（Automesh）

```tcl
# 设置网格尺寸
*meshsize surfs 1 elem=0.5

# 自动网格划分
*createmark surfs 1 "all"
*automesh 1 0 2
```

### 四面体网格（Tetmesh）

```tcl
# 创建四面体网格
*createmark surfs 1 "all"
*tetmesh 1
```

### 拖拽六面体网格（Drag Hex）

```tcl
# 拖拽网格
*dragmesh comps 1 0 0 1 10
```

### Spin 网格（旋转体）

```tcl
# Spin 网格
*spinmesh comps 1 0 0 0 0 0 1 10
```

## 10. 网格质量检查

```tcl
# 检查网格质量
*checkquality comps 1

# 获取质量报告
*createmark elements 1 "all"
*elemmarkquality elements 1
```

## 11. hmbatch 执行注意事项

- **退出码 = 最后一条 Tcl 命令的返回值**，不是成功/失败标志
- 判断成败：检查 stdout 有无 `Tcl/Tk script error`
- ALTAIR_HOME 必须指向 `hwdesktop` 目录（如 `F:\Program Files\Altair\2021\hwdesktop`）
- 命令参数用双引号
- `puts` 命令可以输出文本到 stdout
- **创建实体需要有效的 .hm 模型文件**，查询和修改不需要
- **脚本路径必须是 ASCII 路径**，避免中文路径导致 hmbatch 失败

## 12. 推荐工作流

```
1. get_tcl_guidelines()           → 获取编码规范
2. search_hypermesh_command(...)  → 搜索命令文档，确认语法
3. execute_tcl(command)           → 执行 Tcl 命令
4. get_model_status()             → 验证查询结果
5. generate_script_template(...)  → 获取脚本模板
6. execute_tcl(完整脚本)          → 批量执行
```

## 13. 常见错误

| 错误 | 原因 | 解决 |
|------|------|------|
| `hm_entityinfo: invalid option` | 命令语法不对 | 用 `search_hypermesh_command` 查正确语法 |
| `hm_getmarkvalue: Mark is empty` | mark 上没实体 | 先 `*createmark` 再查询 |
| `can't read "var": no such variable` | 变量未定义 | 先 `set var ...` 再使用 |
| `*createentity` 返回 1 但没创建 | 缺少 .hm 模型文件 | 提供有效模型文件或用 GUI 模式 |
| `*solidblock` 返回 1 但没创建 | 当前组件不存在 | 先创建组件 |
| hmbatch 退出码 104 | ALTAIR_HOME 路径错误 | 指向 hwdesktop 目录 |
| `*automesh` 失败 | 没有网格尺寸控制 | 先 `*meshsize` 设置尺寸 |
| `*tetmesh` 失败 | 表面网格未生成 | 先生成 2D 面网格 |

## 14. 命令可用性总结

| 命令 | 用途 | 前置条件 | 状态 |
|------|------|----------|------|
| `*createmark <type> 1 "all"` | 选择所有实体到 mark | 无 | ✅ |
| `llength [hm_getmark <type> 1]` | 获取实体数量 | 无 | ✅ |
| `hm_entityinfo id <type> "name"` | 按名称获取 ID | 实体存在 | ✅ |
| `hm_entityinfo name <type> <id>` | 获取实体名称 | 实体存在 | ✅ |
| `puts "text"` | 输出文本 | 无 | ✅ |
| `*setvalue <type> ...` | 修改实体属性 | 实体已存在 | ✅ |
| `*solidblock ...` | 创建实体块 | 组件已存在 | ✅ |
| `*createentity comps name=...` | 创建组件 | .hm 模型文件 | ⚠️ 需模型 |
| `*createentity mats name=...` | 创建材料 | .hm 模型文件 | ⚠️ 需模型 |
| `*createentity props name=...` | 创建属性 | .hm 模型文件 + 材料 | ⚠️ 需模型 |
| `*createmark <type> 1 "create" ...` | 选择命令（不是创建） | — | ❌ 不是创建命令 |
| `*renamecollector <type> "old" "new"` | 重命名实体 | 实体存在 | ✅ |
| `*automesh ...` | 面网格划分 | 表面已存在 | ⚠️ 需表面 |
| `*tetmesh ...` | 四面体网格 | 2D 面网格已生成 | ⚠️ 需 2D 网格 |
| `*dragmesh ...` | 拖拽六面体网格 | 几何体已存在 | ⚠️ 需几何 |
| `*spinmesh ...` | Spin 网格 | 旋转体几何 | ⚠️ 需几何 |
| `hm_getthickness <type> <id>` | 查询实体厚度 | 实体存在 | ✅ |
| `*compute_midmesh_thickness ...` | 自动计算厚度并创建属性 | 中面网格已存在 | ⚠️ 需中面网格 |
| `*quad4(id,type,n1,n2,n3,n4,pid)` | 创建 QUAD4 壳单元 | 节点已存在 | ✅ HMASCII |
| `*tria3(id,type,n1,n2,n3,pid)` | 创建 TRIA3 壳单元 | 节点已存在 | ✅ HMASCII |
| `*bar2(id,type,n1,n2,pid)` | 创建 BAR2 梁单元 | 节点已存在 | ✅ HMASCII |
| `*mass(id,type,node,pid)` | 创建 MASS 点质量单元 | 节点已存在 | ✅ HMASCII |
| `*hexa8(id,type,n1,...,n8,pid)` | 创建 HEX8 六面体单元 | 节点已存在 | ✅ HMASCII |
| `*tetra4(id,type,n1,n2,n3,n4,pid)` | 创建 TET4 四面体单元 | 节点已存在 | ✅ HMASCII |
| `*renamecollector <type> "old" "new"` | 重命名实体 | 实体存在 | ✅ |
| `saveas "path"` | 保存模型 | 模型已加载 | ✅ |
| `hm_getvalue <type> id=<id> dataname=<name>` | 查询实体数据名 | 实体存在 | ✅ |
| `*meshsize <type> 1 elem=<size>` | 设置网格尺寸 | 实体已存在 | ✅ |

> AI生成
