from typing import List, Optional
from datetime import datetime
from pydantic import BaseModel, Field


class ProductInfo(BaseModel):
    product_id: str = Field(..., description="商品唯一标识")
    name: str = Field(..., description="商品名称")
    description: str = Field(default="", description="商品描述")
    price: Optional[float] = Field(default=None, description="商品价格")
    original_price: Optional[float] = Field(default=None, description="原价")
    category: Optional[str] = Field(default=None, description="商品分类")
    brand: Optional[str] = Field(default=None, description="品牌")
    features: List[str] = Field(default_factory=list, description="商品特点列表")
    image_urls: List[str] = Field(default_factory=list, description="商品图片URL列表")
    video_urls: List[str] = Field(default_factory=list, description="商品视频URL列表")
    sales_count: Optional[int] = Field(default=None, description="销量")
    rating: Optional[float] = Field(default=None, description="评分")
    platform: str = Field(default="unknown", description="来源平台：taobao, jd, douyin等")
    created_at: datetime = Field(default_factory=datetime.now, description="创建时间")

    class Config:
        from_attributes = True


class ProductRecommendation(BaseModel):
    product: ProductInfo
    unique_selling_points: List[str] = Field(default_factory=list, description="提炼的核心卖点")
    target_audience: str = Field(default="", description="目标受众")
    pain_points: List[str] = Field(default_factory=list, description="目标受众痛点")
