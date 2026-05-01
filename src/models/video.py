from typing import List, Optional
from datetime import datetime
from pydantic import BaseModel, Field


class ShotScript(BaseModel):
    shot_id: str = Field(..., description="镜头ID")
    order: int = Field(..., description="镜头序号")
    duration: float = Field(default=2.0, description="时长(秒)")
    shot_type: str = Field(default="product", description="镜头类型: hook, product, feature, cta")
    visual_description: str = Field(default="", description="视觉描述")
    audio_content: str = Field(default="", description="音频文案")
    subtitle: str = Field(default="", description="字幕文本")
    image_url: Optional[str] = Field(default=None, description="使用的图片URL")
    bg_color: str = Field(default="#0f0f23", description="背景颜色")
    animation: str = Field(default="fade", description="动画效果")
    transition: str = Field(default="crossfade", description="转场效果")


class Storyboard(BaseModel):
    storyboard_id: str = Field(..., description="分镜脚本ID")
    product_id: str = Field(..., description="关联商品ID")
    script_id: str = Field(..., description="关联文案ID")
    aspect_ratio: str = Field(default="9:16", description="宽高比")
    total_duration: float = Field(default=15.0, description="总时长")
    shots: List[ShotScript] = Field(default_factory=list, description="镜头列表")
    style_config: dict = Field(default_factory=dict, description="样式配置")
    music_config: dict = Field(default_factory=dict, description="音乐配置")
    created_at: datetime = Field(default_factory=datetime.now)

    class Config:
        from_attributes = True


class RenderResult(BaseModel):
    render_id: str = Field(..., description="渲染任务ID")
    storyboard_id: str = Field(..., description="分镜脚本ID")
    product_id: str = Field(..., description="商品ID")
    output_path: str = Field(..., description="输出文件路径")
    output_url: Optional[str] = Field(default=None, description="输出文件URL")
    duration: float = Field(default=0.0, description="实际时长")
    file_size: int = Field(default=0, description="文件大小(字节)")
    resolution: str = Field(default="1080x1920", description="分辨率")
    format: str = Field(default="mp4", description="输出格式")
    status: str = Field(default="pending", description="状态: pending, rendering, completed, failed")
    error_message: Optional[str] = Field(default=None, description="错误信息")
    created_at: datetime = Field(default_factory=datetime.now)
    completed_at: Optional[datetime] = Field(default=None)

    class Config:
        from_attributes = True


class VideoDistribution(BaseModel):
    distribution_id: str = Field(..., description="分发ID")
    render_id: str = Field(..., description="渲染ID")
    product_id: str = Field(..., description="商品ID")
    platforms: List[str] = Field(default_factory=list, description="分发平台列表")
    titles: dict = Field(default_factory=dict, description="各平台标题")
    descriptions: dict = Field(default_factory=dict, description="各平台描述")
    tags: dict = Field(default_factory=dict, description="各平台标签")
    status: str = Field(default="pending", description="分发状态")
    platform_urls: dict = Field(default_factory=dict, description="各平台发布URL")
    created_at: datetime = Field(default_factory=datetime.now)
    published_at: Optional[datetime] = Field(default=None)
