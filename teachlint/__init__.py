"""teachlint — 教学设计一致性审计器

给 AI 生成的教学设计做质检的那一层。
规则判定是纯确定性的，LLM 只负责抽取与修复建议生成。
"""
from .model import DesignSpec, Goal, Activity, Assessment, Tool, GAGNE_CATEGORIES
from .rules import audit, AuditReport, Finding, RuleResult, DEFAULT_RULES, load_config
from .report import to_markdown, to_json, to_text
from .docx_reader import read_docx, read_text

__version__ = "0.1.0"
__all__ = ["DesignSpec", "Goal", "Activity", "Assessment", "Tool", "GAGNE_CATEGORIES",
           "audit", "AuditReport", "Finding", "RuleResult", "DEFAULT_RULES", "load_config",
           "to_markdown", "to_json", "to_text", "read_docx", "read_text", "__version__"]
