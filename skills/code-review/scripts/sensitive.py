"""Source files allow known references, unlike raw test observations."""
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "bootstrap/workspace"))
try:
    from credential_checks import sensitive_content, sensitive_key
except ImportError:
    sys.exit("缺少共享敏感信息检查模块 credential_checks.py，请修复 BeeCrew 安装")

SOURCE = re.compile(r"\.(java|kt|scala|py|go|rs|[jt]sx?|[ch](pp)?|cs|rb|php|swift|vue)$", re.I)
