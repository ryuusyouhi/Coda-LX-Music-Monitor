"""Conservative, traceable Chinese display naming for movie resources."""
import re

ALIASES = {"fantaiying": "饭太硬", "feimao": "肥猫", "gaotianliuyun": "高天流云"}
LABELS = {"single": "单元仓", "multi": "多元仓", "local": "本地配置包", "site": "影视网站", "live": "直播列表"}

def name_for(row):
    original = row.get("original_name") or row.get("name") or ""
    if row.get("display_name"):
        return row["display_name"], original, "existing", "locked"
    text = original
    for key, value in ALIASES.items():
        if key in text.lower():
            return value + " · " + LABELS.get(row.get("category"), "资源"), original, "verified-alias", "medium"
    parts = [p.strip() for p in re.split(r"\s*[·|]\s*", text) if p.strip()]
    owner = parts[0].split("/", 1)[0] if parts else text
    detail = parts[-1] if len(parts) > 1 else ""
    detail = re.sub(r"\.(json5?|txt|m3u8?|zip|rar|7z)$", "", detail, flags=re.I)
    detail = re.sub(r"(?i)(tvbox|config|reference|latest|main|default)", " ", detail)
    detail = re.sub(r"[_-]+", " ", detail)
    detail = re.sub(r"\s+", " ", detail).strip()
    base = detail or owner
    base = re.sub(r"[🟢🟡🔴⚪️✨⭐️]+", "", base).strip()
    label = LABELS.get(row.get("category"), "资源")
    if not base or len(base) > 48:
        base = owner or label
    return f"{base} · {label}", original, "source-derived", "low"
