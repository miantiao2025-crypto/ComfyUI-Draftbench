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
from .rh_config_node import DraftbenchRHConfigNode
from .song_node import DraftbenchSongNode
from .speech_node import DraftbenchSpeechNode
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
    "DraftbenchRHConfig": DraftbenchRHConfigNode,
    "DraftbenchSpeech": DraftbenchSpeechNode,
    "DraftbenchSong": DraftbenchSongNode,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "DraftbenchConfig": "CaiZidong视觉工场 配置",
    "DraftbenchText": "CaiZidong视觉工场 文本生成",
    "DraftbenchImage": "CaiZidong视觉工场 图像生成",
    "DraftbenchVideo": "CaiZidong视觉工场 视频生成",
    "DraftbenchPrompt": "CaiZidong视觉工场 提示词",
    "DraftbenchPreview": "CaiZidong视觉工场 预览",
    "DraftbenchExport": "CaiZidong视觉工场 设计稿导出 PSD/AI",
    "DraftbenchLongImage": "CaiZidong视觉工场 长图拼接",
    "DraftbenchLayout": "CaiZidong视觉工场 版式框",
    "DraftbenchComposite": "CaiZidong视觉工场 排版合成",
    "DraftbenchGrid": "CaiZidong视觉工场 宫格拼图",
    "DraftbenchUpload": "CaiZidong视觉工场 上传·媒体转地址",
    "DraftbenchRatio": "CaiZidong视觉工场 画幅",
    "DraftbenchRHConfig": "CaiZidong视觉工场 RH 配置",
    "DraftbenchSpeech": "CaiZidong视觉工场 语音",
    "DraftbenchSong": "CaiZidong视觉工场 歌曲",
}

__all__ = ["NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS"]