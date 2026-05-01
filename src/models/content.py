from typing import List, Optional
from datetime import datetime
from pydantic import BaseModel, Field


class VideoScript(BaseModel):
    script_id: str = Field(..., description="脚本唯一标识")
    product_id: str = Field(..., description="关联商品ID")
    title: str = Field(..., description="视频标题")
    hook_text: str = Field(..., description="开头钩子文案")
    problem_text: str = Field(default="", description="痛点描述文案")
    solution_text: str = Field(default="", description="解决方案文案")
    benefit_text: str = Field(default="", description="利益点文案")
    cta_text: str = Field(..., description="行动号召文案")
    hashtags: List[str] = Field(default_factory=list, description="话题标签")
    duration_seconds: float = Field(default=15.0, description="总时长（秒）")
    created_at: datetime = Field(default_factory=datetime.now)

    class Config:
        from_attributes = True


class ShotConfig(BaseModel):
    shot_id: str = Field(..., description="镜头ID")
    shot_order: int = Field(..., description="镜头顺序")
    duration: float = Field(default=2.0, description="镜头时长（秒）")
    shot_type: str = Field(default="product_show", description="镜头类型：hook, product_show, feature, cta")
    text_content: str = Field(default="", description="字幕文案")
    voice_over: Optional[str] = Field(default=None, description="配音文案")
    image_url: Optional[str] = Field(default=None, description="使用的图片URL")
    bg_color: str = Field(default="#1a1a2e", description="背景颜色")
    text_style: str = Field(default="default", description="文字样式")
    animation: str = Field(default="fade", description="动画效果：fade, slide, scale, rotate")
    transition: str = Field(default="dissolve", description="转场效果")
    music_style: Optional[str] = Field(default=None, description="背景音乐风格")
