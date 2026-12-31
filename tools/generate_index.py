"""Generate the HyperMesh command index from local HTML documentation.

Usage:
    python -m tools.generate_index                          # Use default docs path
    python -m tools.generate_index --docs "C:/path/to/hm"  # Custom docs path
    python -m tools.generate_index --output index.json     # Custom output path

The default docs path is resolved from the HYPERMESH_DOCS_PATH environment
variable, or falls back to the standard Altair installation path.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

# Add parent to path for imports
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.parse_html import parse_all_html


# Common Chinese keywords for HyperMesh domain terms
CJK_KEYWORD_MAP = {
    # Entity types
    "node": "节点", "nodes": "节点",
    "element": "单元", "elements": "单元",
    "shell": "壳单元", "solid": "实体单元", "beam": "梁单元",
    "spring": "弹簧单元", "mass": "质量单元", "rigid": "刚性单元",
    "spc": "约束", "load": "载荷", "loads": "载荷",
    "material": "材料", "properties": "属性",
    "component": "组件", "components": "组件",
    "system": "坐标系", "systems": "坐标系",
    "mark": "标记", "marks": "标记",
    "surface": "面", "surfaces": "面",
    "line": "线", "lines": "线",
    "point": "点", "points": "点",
    "vector": "向量", "direction": "方向",
    "coordinate": "坐标",
    # Operations
    "create": "创建", "delete": "删除", "edit": "编辑",
    "modify": "修改", "query": "查询", "get": "获取",
    "set": "设置", "find": "查找", "search": "搜索",
    "list": "列表", "display": "显示", "hide": "隐藏",
    "plot": "绘制", "show": "显示",
    "rotate": "旋转", "translate": "平移", "scale": "缩放",
    "zoom": "缩放", "pan": "平移",
    "select": "选择", "deselect": "取消选择",
    "export": "导出", "import": "导入", "save": "保存", "open": "打开",
    "assign": "分配", "redefine": "重定义",
    "mesh": "网格", "meshsize": "网格尺寸",
    "quality": "质量", "check": "检查",
    "transform": "变换", "transformations": "变换",
    "view": "视图", "window": "窗口",
    "panel": "面板", "menu": "菜单",
    "template": "模板", "card": "卡片",
    "browser": "浏览器", "collector": "收集器",
    "entity": "实体", "entities": "实体",
    "database": "数据库",
    "batch": "批处理", "script": "脚本",
    "tcl": "tcl脚本", "command": "命令",
    # Misc
    "hypermesh": "hypermesh有限元前处理",
    "hyperworks": "hyperworks",
    "altair": "altair",
    "fe": "有限元",
    "model": "模型",
    "part": "部件",
    "assembly": "总成",
    "interface": "界面",
    "connector": "连接",
    "bolt": "螺栓",
    "weld": "焊缝",
    "spot": "焊点",
    "seam": "焊缝",
    "gap": "间隙",
    "contact": "接触",
    "output": "输出",
    "input": "输入",
    "request": "请求",
    "history": "历史",
    "animation": "动画",
    "contour": "等值线", "iso": "等值面",
    "deformed": "变形",
    "result": "结果",
    "stress": "应力", "strain": "应变",
    "displacement": "位移",
    "frequency": "频率",
    "mode": "模态",
    "optimization": "优化",
    "topology": "拓扑",
    "shape": "形状",
    "size": "尺寸",
    "angle": "角度",
    "length": "长度",
    "area": "面积",
    "volume": "体积",
    "thickness": "厚度",
    "property": "属性",
    "value": "值",
    "name": "名称",
    "id": "编号",
    "type": "类型",
    "option": "选项",
    "flag": "标志",
    "error": "错误",
    "example": "示例",
    "syntax": "语法",
    "description": "描述",
    "version": "版本",
}


def generate_keywords(name: str, shortdesc: str, description: str,
                      parameters: list[dict], options: list[dict]) -> list[str]:
    """Generate search keywords for a command, including Chinese translations."""
    keywords = set()

    # Add the command name itself
    keywords.add(name)
    # Add name without common prefixes
    clean_name = name.lstrip("*").lstrip("_")
    if clean_name != name:
        keywords.add(clean_name)

    # Add words from short description and description
    searchable = f"{shortdesc} {description}"
    for word in searchable.split():
        w = word.strip(".,;:!?()[]{}<>\"'")
        if len(w) > 2 and w.isalnum():
            keywords.add(w.lower())

    # Add parameter names
    for p in parameters:
        pname = p.get("name", "").strip("?\"'")
        if pname:
            keywords.add(pname.lower())
            # Add Chinese translation if available
            for eng, chn in CJK_KEYWORD_MAP.items():
                if eng in pname.lower():
                    keywords.add(chn)

    # Add option names
    for opt in options:
        opt_name = opt.get("name", "").strip("?\"'")
        if opt_name:
            keywords.add(opt_name.lower())

    # Add Chinese translations for common terms in description
    for eng, chn in CJK_KEYWORD_MAP.items():
        if eng in searchable.lower():
            keywords.add(chn)

    return sorted(keywords)


def generate_index(docs_dir: str, output_path: str) -> dict:
    """Parse all HTML files and build the index JSON.

    Args:
        docs_dir: Path to the HyperMesh reference/hm/ directory.
        output_path: Path to write the index JSON.

    Returns:
        The index dict (also written to output_path).
    """
    print(f"Parsing HTML files from: {docs_dir}")
    parsed = parse_all_html(docs_dir)
    commands = parsed["commands"] if isinstance(parsed, dict) else parsed
    deprecated = parsed.get("deprecated", []) if isinstance(parsed, dict) else []
    print(f"Found {len(commands)} commands, {len(deprecated)} deprecated mappings")

    # Generate keywords for each command
    for cmd in commands:
        cmd["keywords"] = generate_keywords(
            cmd["name"],
            cmd.get("shortdesc", ""),
            cmd.get("description", ""),
            cmd.get("parameters", []),
            cmd.get("options", []),
        )

    # Build category summary
    categories = {}
    for cmd in commands:
        cat = cmd.get("category", "unknown")
        categories[cat] = categories.get(cat, 0) + 1

    index = {
        "metadata": {
            "version": "0.2.0",
            "source": docs_dir,
            "total_commands": len(commands),
            "total_deprecated": len(deprecated),
            "categories": categories,
        },
        "commands": commands,
        "deprecated": deprecated,
    }

    # Write index
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    with open(output, "w", encoding="utf-8") as f:
        json.dump(index, f, ensure_ascii=False, indent=2)
    print(f"Index written to: {output}")
    print(f"  Total commands: {len(commands)}")
    print(f"  Categories: {categories}")

    return index


def main():
    parser = argparse.ArgumentParser(
        description="Generate HyperMesh command index from HTML documentation"
    )
    parser.add_argument(
        "--docs",
        default=os.environ.get(
            "HYPERMESH_DOCS_PATH",
            r"F:\Program Files\Altair\2021\help\hwdesktop\hwd\topics\reference\hm",
        ),
        help="Path to HyperMesh reference/hm/ directory",
    )
    parser.add_argument(
        "--output",
        default=str(Path(__file__).resolve().parent / "hypermesh_index.json"),
        help="Output path for the index JSON",
    )
    args = parser.parse_args()

    generate_index(args.docs, args.output)


if __name__ == "__main__":
    main()
