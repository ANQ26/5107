import json
import uuid
from typing import Optional, List, Dict, Any
from loguru import logger
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

try:
    from openai import OpenAI
    HAS_OPENAI = True
except ImportError:
    HAS_OPENAI = False
    logger.warning("OpenAI SDK not installed. Qwen service may not work properly.")

from src.models.product import ProductInfo, ProductRecommendation
from src.models.content import VideoScript
from src.models.video import Storyboard, ShotScript
from config.settings import settings


class QwenServiceError(Exception):
    pass


class QwenService:
    def __init__(self):
        self.api_key = settings.QWEN_API_KEY
        self.base_url = settings.QWEN_BASE_URL
        self.model = settings.QWEN_MODEL
        self.vl_model = settings.QWEN_VL_MODEL
        self._client: Optional[Any] = None
        
        if not self.api_key:
            logger.warning("QWEN_API_KEY not set. Using mock mode.")
            self._mock_mode = True
        else:
            self._mock_mode = False
            self._init_client()
    
    def _init_client(self):
        if HAS_OPENAI and self.api_key:
            self._client = OpenAI(
                api_key=self.api_key,
                base_url=self.base_url
            )
    
    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type((QwenServiceError, ConnectionError, TimeoutError))
    )
    async def _call_llm(self, messages: List[Dict], system_prompt: Optional[str] = None, 
                        max_tokens: int = 2000, temperature: float = 0.7) -> str:
        if self._mock_mode:
            return self._mock_response(messages)
        
        if not self._client:
            raise QwenServiceError("LLM client not initialized")
        
        full_messages = []
        if system_prompt:
            full_messages.append({"role": "system", "content": system_prompt})
        full_messages.extend(messages)
        
        try:
            response = self._client.chat.completions.create(
                model=self.model,
                messages=full_messages,
                max_tokens=max_tokens,
                temperature=temperature
            )
            return response.choices[0].message.content
        except Exception as e:
            logger.error(f"Qwen API call failed: {str(e)}")
            raise QwenServiceError(f"LLM call failed: {str(e)}") from e
    
    def _mock_response(self, messages: List[Dict]) -> str:
        user_message = messages[-1]["content"] if messages else ""
        
        if "卖点" in user_message or "product" in user_message.lower():
            return json.dumps({
                "unique_selling_points": ["高品质材质", "性价比高", "设计时尚", "功能实用"],
                "target_audience": "25-45岁注重生活品质的消费者",
                "pain_points": ["找不到合适的产品", "担心质量问题", "预算有限"]
            }, ensure_ascii=False)
        
        if "文案" in user_message or "script" in user_message.lower():
            return json.dumps({
                "title": "这个好物一定要推荐给大家！",
                "hook_text": "别划走！今天这个好物真的绝了！",
                "problem_text": "是不是还在为找不到好用的产品而烦恼？",
                "solution_text": "这款产品完美解决了你的所有痛点！",
                "benefit_text": "现在下单还有限时优惠，错过就要等一年！",
                "cta_text": "赶紧点击下方小黄车抢购吧！",
                "hashtags": ["#好物推荐", "#性价比之王", "#限时优惠"]
            }, ensure_ascii=False)
        
        if "分镜" in user_message or "storyboard" in user_message.lower():
            return json.dumps({
                "total_duration": 15.0,
                "aspect_ratio": "9:16",
                "shots": [
                    {
                        "order": 1,
                        "duration": 2.5,
                        "shot_type": "hook",
                        "visual_description": "产品特写，配合文字动画",
                        "audio_content": "别划走！今天这个好物真的绝了！",
                        "subtitle": "别划走！好物推荐",
                        "bg_color": "#FF6B6B",
                        "animation": "scale"
                    },
                    {
                        "order": 2,
                        "duration": 3.0,
                        "shot_type": "product",
                        "visual_description": "产品全身展示",
                        "audio_content": "这款产品采用高品质材质，做工精细",
                        "subtitle": "高品质材质 做工精细",
                        "bg_color": "#4ECDC4",
                        "animation": "fade"
                    },
                    {
                        "order": 3,
                        "duration": 4.0,
                        "shot_type": "feature",
                        "visual_description": "功能特点逐一展示",
                        "audio_content": "它不仅设计时尚，功能也非常实用",
                        "subtitle": "时尚设计 功能实用",
                        "bg_color": "#45B7D1",
                        "animation": "slide"
                    },
                    {
                        "order": 4,
                        "duration": 3.0,
                        "shot_type": "feature",
                        "visual_description": "价格对比展示",
                        "audio_content": "关键是价格还这么划算",
                        "subtitle": "性价比超高",
                        "bg_color": "#96CEB4",
                        "animation": "fade"
                    },
                    {
                        "order": 5,
                        "duration": 2.5,
                        "shot_type": "cta",
                        "visual_description": "行动号召，引导下单",
                        "audio_content": "赶紧点击小黄车抢购吧！",
                        "subtitle": "点击抢购",
                        "bg_color": "#FFEAA7",
                        "animation": "scale"
                    }
                ]
            }, ensure_ascii=False)
        
        return "{}"
    
    async def analyze_product(self, product: ProductInfo) -> ProductRecommendation:
        logger.info(f"Analyzing product: {product.product_id}")
        
        system_prompt = """你是一位专业的电商产品分析师和营销专家。
请根据提供的商品信息，分析并输出以下内容：
1. unique_selling_points: 提炼3-5个核心卖点
2. target_audience: 描述目标受众群体
3. pain_points: 分析目标受众的2-3个痛点

请严格以JSON格式输出，不要有其他内容。"""
        
        product_desc = f"""
商品名称: {product.name}
商品描述: {product.description}
价格: {product.price if product.price else '未知'}
分类: {product.category if product.category else '未知'}
品牌: {product.brand if product.brand else '未知'}
特点: {', '.join(product.features) if product.features else '无'}
销量: {product.sales_count if product.sales_count else '未知'}
评分: {product.rating if product.rating else '未知'}
        """
        
        messages = [{"role": "user", "content": f"请分析以下商品信息：\n{product_desc}"}]
        
        try:
            response = await self._call_llm(messages, system_prompt, temperature=0.8)
            analysis = json.loads(response)
            
            return ProductRecommendation(
                product=product,
                unique_selling_points=analysis.get("unique_selling_points", []),
                target_audience=analysis.get("target_audience", ""),
                pain_points=analysis.get("pain_points", [])
            )
        except Exception as e:
            logger.error(f"Product analysis failed: {str(e)}")
            return ProductRecommendation(
                product=product,
                unique_selling_points=["高品质", "性价比高", "实用耐用"],
                target_audience="广大消费者",
                pain_points=["找不到合适的产品", "担心质量问题"]
            )
    
    async def generate_video_script(self, product: ProductInfo, 
                                    recommendation: ProductRecommendation) -> VideoScript:
        logger.info(f"Generating video script for product: {product.product_id}")
        
        system_prompt = """你是一位专业的短视频脚本创作专家，擅长抖音/TikTok等平台的电商种草视频创作。
请根据商品信息和分析结果，创作一个15-30秒的竖屏短视频文案。

请以JSON格式输出以下内容：
1. title: 吸引眼球的视频标题（20字以内）
2. hook_text: 开头钩子文案（3-5秒，要立即抓住用户）
3. problem_text: 痛点描述文案（描述用户的问题）
4. solution_text: 解决方案文案（介绍产品如何解决问题）
5. benefit_text: 利益点文案（强调性价比、优惠等）
6. cta_text: 行动号召文案（引导下单）
7. hashtags: 3-5个相关话题标签

语言风格要口语化、有感染力，符合短视频平台特点。"""
        
        context = f"""
商品信息：
- 名称: {product.name}
- 描述: {product.description}
- 价格: {product.price if product.price else '优惠价'}
- 分类: {product.category if product.category else '精选好物'}

产品分析：
- 核心卖点: {', '.join(recommendation.unique_selling_points)}
- 目标受众: {recommendation.target_audience}
- 用户痛点: {', '.join(recommendation.pain_points)}
        """
        
        messages = [{"role": "user", "content": f"请创作以下商品的短视频文案：\n{context}"}]
        
        try:
            response = await self._call_llm(messages, system_prompt, temperature=0.9)
            script_data = json.loads(response)
            
            return VideoScript(
                script_id=f"script_{uuid.uuid4().hex[:8]}",
                product_id=product.product_id,
                title=script_data.get("title", f"{product.name} 好物推荐"),
                hook_text=script_data.get("hook_text", "别划走！这个好物一定要推荐给你！"),
                problem_text=script_data.get("problem_text", ""),
                solution_text=script_data.get("solution_text", ""),
                benefit_text=script_data.get("benefit_text", ""),
                cta_text=script_data.get("cta_text", "赶紧点击下方小黄车抢购吧！"),
                hashtags=script_data.get("hashtags", ["#好物推荐", "#性价比", "#限时优惠"]),
                duration_seconds=settings.DEFAULT_VIDEO_DURATION
            )
        except Exception as e:
            logger.error(f"Script generation failed: {str(e)}")
            return VideoScript(
                script_id=f"script_{uuid.uuid4().hex[:8]}",
                product_id=product.product_id,
                title=f"{product.name} 好物推荐",
                hook_text="别划走！这个好物一定要推荐给你！",
                problem_text="是不是还在为找不到好用的产品而烦恼？",
                solution_text="这款产品完美解决你的问题！",
                benefit_text="现在下单还有优惠！",
                cta_text="赶紧点击小黄车抢购吧！",
                hashtags=["#好物推荐", "#性价比", "#限时优惠"],
                duration_seconds=15.0
            )
    
    async def generate_storyboard(self, product: ProductInfo, 
                                   script: VideoScript) -> Storyboard:
        logger.info(f"Generating storyboard for product: {product.product_id}")
        
        system_prompt = """你是一位专业的短视频分镜师，擅长9:16竖屏视频的分镜设计。
请根据商品信息和视频文案，创建一个详细的分镜脚本。

请以JSON格式输出以下内容：
1. total_duration: 总时长（秒）
2. aspect_ratio: 宽高比（固定为"9:16"）
3. shots: 镜头列表，每个镜头包含：
   - order: 镜头序号（从1开始）
   - duration: 该镜头时长（秒）
   - shot_type: 镜头类型（hook, product, feature, cta）
   - visual_description: 视觉描述
   - audio_content: 音频文案（配音）
   - subtitle: 字幕文本
   - bg_color: 背景颜色（十六进制，如#FF6B6B）
   - animation: 动画效果（fade, slide, scale, rotate）
   - transition: 转场效果（crossfade, dissolve, wipe）

镜头数量建议5-7个，总时长15-30秒。
每个镜头时长根据内容需要分配，hook和cta镜头稍短，产品展示镜头稍长。"""
        
        context = f"""
商品信息：
- 名称: {product.name}
- 图片数量: {len(product.image_urls)} 张

视频文案：
- 标题: {script.title}
- 钩子文案: {script.hook_text}
- 痛点描述: {script.problem_text}
- 解决方案: {script.solution_text}
- 利益点: {script.benefit_text}
- 行动号召: {script.cta_text}
        """
        
        messages = [{"role": "user", "content": f"请创建以下商品的分镜脚本：\n{context}"}]
        
        try:
            response = await self._call_llm(messages, system_prompt, temperature=0.85)
            storyboard_data = json.loads(response)
            
            shots = []
            for shot_data in storyboard_data.get("shots", []):
                shot = ShotScript(
                    shot_id=f"shot_{uuid.uuid4().hex[:8]}",
                    order=shot_data.get("order", 1),
                    duration=shot_data.get("duration", 2.0),
                    shot_type=shot_data.get("shot_type", "product"),
                    visual_description=shot_data.get("visual_description", ""),
                    audio_content=shot_data.get("audio_content", ""),
                    subtitle=shot_data.get("subtitle", ""),
                    bg_color=shot_data.get("bg_color", "#1a1a2e"),
                    animation=shot_data.get("animation", "fade"),
                    transition=shot_data.get("transition", "crossfade")
                )
                shots.append(shot)
            
            return Storyboard(
                storyboard_id=f"storyboard_{uuid.uuid4().hex[:8]}",
                product_id=product.product_id,
                script_id=script.script_id,
                aspect_ratio=storyboard_data.get("aspect_ratio", "9:16"),
                total_duration=storyboard_data.get("total_duration", 15.0),
                shots=shots,
                style_config={
                    "font_family": "Arial",
                    "font_size": 48,
                    "text_color": "#FFFFFF",
                    "subtitle_position": "bottom"
                },
                music_config={
                    "style": "upbeat",
                    "volume": 0.3
                }
            )
        except Exception as e:
            logger.error(f"Storyboard generation failed: {str(e)}")
            return self._generate_default_storyboard(product, script)
    
    def _generate_default_storyboard(self, product: ProductInfo, 
                                      script: VideoScript) -> Storyboard:
        shots = [
            ShotScript(
                shot_id=f"shot_{uuid.uuid4().hex[:8]}",
                order=1,
                duration=2.5,
                shot_type="hook",
                visual_description="产品特写展示",
                audio_content=script.hook_text,
                subtitle=script.hook_text[:20] if len(script.hook_text) > 20 else script.hook_text,
                bg_color="#FF6B6B",
                animation="scale",
                transition="crossfade"
            ),
            ShotScript(
                shot_id=f"shot_{uuid.uuid4().hex[:8]}",
                order=2,
                duration=3.0,
                shot_type="product",
                visual_description="产品全身展示",
                audio_content=script.solution_text or "这款产品真的很棒",
                subtitle=script.solution_text[:20] if script.solution_text and len(script.solution_text) > 20 else (script.solution_text or "产品展示"),
                bg_color="#4ECDC4",
                animation="fade",
                transition="crossfade"
            ),
            ShotScript(
                shot_id=f"shot_{uuid.uuid4().hex[:8]}",
                order=3,
                duration=3.5,
                shot_type="feature",
                visual_description="功能特点展示",
                audio_content=script.benefit_text or "性价比超高",
                subtitle=script.benefit_text[:20] if script.benefit_text and len(script.benefit_text) > 20 else (script.benefit_text or "功能特点"),
                bg_color="#45B7D1",
                animation="slide",
                transition="crossfade"
            ),
            ShotScript(
                shot_id=f"shot_{uuid.uuid4().hex[:8]}",
                order=4,
                duration=2.5,
                shot_type="cta",
                visual_description="行动号召",
                audio_content=script.cta_text,
                subtitle=script.cta_text[:20] if len(script.cta_text) > 20 else script.cta_text,
                bg_color="#FFEAA7",
                animation="scale",
                transition="crossfade"
            )
        ]
        
        return Storyboard(
            storyboard_id=f"storyboard_{uuid.uuid4().hex[:8]}",
            product_id=product.product_id,
            script_id=script.script_id,
            aspect_ratio="9:16",
            total_duration=11.5,
            shots=shots,
            style_config={
                "font_family": "Arial",
                "font_size": 48,
                "text_color": "#FFFFFF",
                "subtitle_position": "bottom"
            },
            music_config={
                "style": "upbeat",
                "volume": 0.3
            }
        )


qwen_service = QwenService()
