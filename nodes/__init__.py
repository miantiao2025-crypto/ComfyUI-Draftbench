"""节点注册表：新增节点只需在这里挂一行。"""

from .composite_node import DraftbenchCompositeNode
from .config_node import DraftbenchConfigNode
from .design_node import DraftbenchExportNode
from .grid_node import DraftbenchGridNode
from .image_node import DraftbenchImageNode
from .layout_node import DraftbenchLayoutNode
from .llm_node import DraftbenchTextNode
from .long_node import DraftbenchLongImageNode
from .prompt_node import DraftbenchPromptNode
from .preview_node import DraftbenchPreviewNode
from .ratio_node import DraftbenchRatioNode
from .upload_node import DraftbenchUploadNode
from .video_node import DraftbenchVideoNode

NODE_CLASS_MAPPINGS = {
    "DraftbenchConfig": DraftbenchConfigNode,
    "DraftbenchText": DraftbenchTextNode,
    "DraftbenchImage": DraftbenchImageNode,
    "DraftbenchVideo": DraftbenchVideoNode,
    "DraftbenchPrompt": DraftbenchPromptNode,
    "DraftbenchPreview": DraftbenchPreviewNode,
    "DraftbenchExport": DraftbenchExportNode,
    "DraftbenchLongImage": DraftbenchLongImageNode,
    "DraftbenchLayout": DraftbenchLayoutNode,
    "DraftbenchComposite": DraftbenchCompositeNode,
    "DraftbenchGrid": DraftbenchGridNode,
    "DraftbenchUpload": DraftbenchUploadNode,
    "DraftbenchRatio": DraftbenchRatioNode,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "DraftbenchConfig": "稿台 配置 (Draftbench)",
    "DraftbenchText": "稿台 文本生成 (Draftbench)",
    "DraftbenchImage": "稿台 图像生成 (Draftbench)",
    "DraftbenchVideo": "稿台 视频生成 (Draftbench)",
    "DraftbenchPrompt": "稿台 提示词 (Draftbench)",
    "DraftbenchPreview": "稿台 预览 (Draftbench)",
    "DraftbenchExport": "稿台 设计稿导出 PSD/AI (Draftbench)",
    "DraftbenchLongImage": "稿台 长图拼接 (Draftbench)",
    "DraftbenchLayout": "稿台 版式框 (Draftbench)",
    "DraftbenchComposite": "稿台 排版合成 (Draftbench)",
    "DraftbenchGrid": "稿台 宫格拼图 (Draftbench)",
    "DraftbenchUpload": "稿台 上传·媒体转URL (Draftbench)",
    "DraftbenchRatio": "稿台 画幅 (Draftbench)",
}

__all__ = ["NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS"]