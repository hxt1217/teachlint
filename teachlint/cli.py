"""teachlint — 教学设计一致性审计器

命令行：
    teachlint serve                    启动浏览器工作台（教学设计质量工作台）
    teachlint audit   <文档>            抽取 → 审计 → 报告
    teachlint extract <文档>            只抽取，存为 spec.json
    teachlint check   <spec.json>       对已有 spec 审计（无需 API）
    teachlint rules                     列出规则
"""
from __future__ import annotations

import json
import os
import sys
import threading
import webbrowser

import click

from .docx_reader import read_text
from .extract import extract_design, generate_suggestions
from .llm import LLM, LLMConfig, PROVIDERS
from .model import DesignSpec
from .report import to_markdown, to_json, to_text
from .rules import DEFAULT_RULES, audit, load_config

__version__ = "1.0.0"


def _build_llm(provider: str, model: str | None, base_url: str | None,
               api_key: str | None, temperature: float) -> LLM:
    cfg = LLMConfig(provider=provider, model=model, base_url=base_url,
                    api_key=api_key, temperature=temperature)
    return LLM(cfg)


@click.group()
@click.version_option(__version__)
def cli():
    """教学设计一致性审计器 —— 给 AI 生成的教学设计做质检的那一层。"""


@cli.command()
@click.argument("document")
@click.option("--provider", default=os.environ.get("LLM_PROVIDER", "deepseek"),
              help=f"模型服务商，可选：{'、'.join(PROVIDERS)}")
@click.option("--model", default=None, help="模型名，留空用 provider 默认值")
@click.option("--base-url", default=None, help="OpenAI 兼容接口地址")
@click.option("--api-key", default=None, help="API Key（建议写进 .env，别在命令行明文传）")
@click.option("--temperature", default=0.1, type=float)
@click.option("--out", "out_path", default=None, help="报告输出路径（.md 或 .json）")
@click.option("--spec-out", default=None, help="把抽取出的 DesignSpec 存到这里")
@click.option("--no-suggest", is_flag=True, help="跳过 LLM 生成修复建议")
@click.option("--config", default=None, help="规则配置文件（rules_config.json）")
def audit_cmd(document, provider, model, base_url, api_key, temperature,
              out_path, spec_out, no_suggest, config):
    """对一份教学设计文档做完整审计。"""
    click.echo(f"[1/4] 读取文档 {document}")
    md = read_text(document)
    click.echo(f"      {len(md)} 字符")

    llm = _build_llm(provider, model, base_url, api_key, temperature)
    click.echo(f"[2/4] 抽取设计结构（{provider}）…")
    spec = extract_design(md, llm)
    click.echo(f"      目标 {len(spec.goals)} / 活动 {len(spec.activities)} / "
               f"评价 {len(spec.assessments)} / 工具 {len(spec.tools)}")
    if spec_out:
        with open(spec_out, "w", encoding="utf-8") as f:
            f.write(spec.to_json())
        click.echo(f"      已保存 spec → {spec_out}")

    click.echo("[3/4] 运行确定性规则…")
    rep = audit(spec, load_config(config))
    click.echo(f"      得分 {rep.score}/100，发现 {len(rep.findings)} 项")

    suggestions = {}
    if not no_suggest and rep.findings:
        click.echo("[4/4] 生成修复建议…")
        try:
            suggestions = generate_suggestions(rep.findings, llm)
        except Exception as e:      # noqa: BLE001
            click.echo(f"      建议生成失败（不影响审计结果）：{e}")
    else:
        click.echo("[4/4] 跳过修复建议")

    md_text = to_markdown(rep, suggestions)
    if out_path:
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(md_text)
        click.echo(f"\n报告已写出 → {out_path}")
    else:
        click.echo("\n" + to_text(rep))
    return rep


@cli.command()
@click.argument("document")
@click.option("--provider", default=os.environ.get("LLM_PROVIDER", "deepseek"))
@click.option("--model", default=None)
@click.option("--base-url", default=None)
@click.option("--api-key", default=None)
@click.option("-o", "--out", "out_path", default="spec.json")
def extract_cmd(document, provider, model, base_url, api_key, out_path):
    """只做抽取，产出 spec.json（之后可离线审计）。"""
    md = read_text(document)
    llm = _build_llm(provider, model, base_url, api_key, 0.1)
    spec = extract_design(md, llm)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(spec.to_json())
    click.echo(f"spec → {out_path}  (目标 {len(spec.goals)} / 活动 {len(spec.activities)} / "
               f"评价 {len(spec.assessments)} / 工具 {len(spec.tools)})")


@cli.command()
@click.argument("spec_path")
@click.option("--out", "out_path", default=None, help="报告输出路径")
@click.option("--config", default=None)
def check_cmd(spec_path, out_path, config):
    """对已有 spec.json 做审计，不需要 API Key。"""
    with open(spec_path, "r", encoding="utf-8") as f:
        spec = DesignSpec.from_json(f.read())
    rep = audit(spec, load_config(config))
    if out_path:
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(to_markdown(rep))
        click.echo(f"报告已写出 → {out_path}")
    else:
        click.echo(to_text(rep))


@cli.command()
@click.option("--host", default="127.0.0.1", help="监听地址")
@click.option("--port", default=8100, help="端口")
@click.option("--open/--no-open", "open_browser", default=True, help="启动后自动打开浏览器")
def serve(host, port, open_browser):
    """启动教学设计质量工作台（浏览器界面）。"""
    try:
        import uvicorn
    except ImportError:
        raise click.ClickException(
            "启动界面需要两个可选依赖：pip install fastapi uvicorn\n"
            "（不装也能用命令行：teachlint audit / check / web）")

    url = f"http://{host}:{port}/"
    click.echo("teachlint 教学设计质量工作台")
    click.echo(f"  → {url}")
    click.echo("  · 上传 .docx 后三栏联动：问题清单 → 原文（可直接改）→ 批注与建议")
    click.echo("  · 判定层零模型调用；AI 参考文案只给方向，写什么由人决定")
    click.echo("  · Ctrl+C 停止\n")
    if open_browser:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    uvicorn.run("teachlint.app:app", host=host, port=port, log_level="warning")


@cli.command()
def rules():
    """列出全部一致性规则。"""
    for r in DEFAULT_RULES:
        click.echo(f"{r.id}  {r.name}   (权重 {r.weight})")
        click.echo(f"    {r.description}")


@cli.command()
@click.option("--out", "out_path", default="rules_config.json")
def init_config(out_path):
    """生成默认规则配置模板。"""
    cfg = {"disabled_rules": [],
           "weights": {r.id: r.weight for r in DEFAULT_RULES},
           "_comment": "改 weights 调权重；写进 disabled_rules 可停用某条规则"}
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    click.echo(f"配置模板 → {out_path}")


@cli.command()
@click.argument("document")
@click.option("--out", "out_path", default="teachlint_report.html",
              help="HTML 报告输出路径")
@click.option("--provider", default=os.environ.get("LLM_PROVIDER", "deepseek"))
@click.option("--model", default=None)
@click.option("--base-url", default=None)
@click.option("--api-key", default=None)
@click.option("--no-suggest", is_flag=True, help="不生成修复建议")
@click.option("--config", default=None, help="规则配置文件")
def web_cmd(document, out_path, provider, model, base_url, api_key,
            no_suggest, config):
    """生成交互式网页报告：问题可点开、定位到原文表格。"""
    from .docx_reader import read_docx
    from .heuristic import extract_heuristic
    from .web import build_payload, render_html

    click.echo(f"[1/4] 读取文档 {document}")
    doc = read_docx(document)
    tables = [{"index": t.index, "caption": t.caption,
               "header": t.header, "rows": t.rows} for t in doc.tables]
    click.echo(f"      {len(doc.paragraphs)} 段 / {len(tables)} 张表")

    click.echo("[2/4] 抽取设计结构…")
    llm = _build_llm(provider, model, base_url, api_key, 0.1)
    try:
        spec = extract_design(doc.to_markdown(), llm)
        click.echo("      （LLM 抽取路径）")
    except Exception as e:      # noqa: BLE001
        click.echo(f"      LLM 抽取不可用（{e}），改用规则化抽取")
        spec = extract_heuristic(doc)
    click.echo(f"      目标 {len(spec.goals)} / 活动 {len(spec.activities)} / "
               f"评价 {len(spec.assessments)} / 工具 {len(spec.tools)}")

    click.echo("[3/4] 运行确定性规则…")
    rep = audit(spec, load_config(config))
    click.echo(f"      得分 {rep.score}/100，发现 {len(rep.findings)} 项")

    suggestions = {}
    if not no_suggest and rep.findings:
        click.echo("[4/4] 生成修复建议…")
        try:
            suggestions = generate_suggestions(rep.findings, llm)
        except Exception as e:      # noqa: BLE001
            click.echo(f"      建议生成失败（不影响审计结果）：{e}")
    else:
        click.echo("[4/4] 跳过修复建议")

    payload = build_payload(spec, rep, suggestions, tables)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(render_html(payload))
    click.echo(f"\n网页报告已写出 → {out_path}")
    click.echo("双击用浏览器打开即可。")


if __name__ == "__main__":
    cli()
