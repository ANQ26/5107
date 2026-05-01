import os
import uuid
import asyncio
from typing import Optional, List, Dict, Any
from pathlib import Path
from datetime import datetime
from loguru import logger

try:
    import cv2
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont, ImageColor
    HAS_CV2 = True
except ImportError:
    HAS_CV2 = False
    logger.warning("OpenCV/PIL not installed. Video rendering will use mock mode.")

from src.models.video import Storyboard, ShotScript, RenderResult
from src.models.product import ProductInfo
from config.settings import settings


class HyperFramesRenderError(Exception):
    pass


class AnimationEngine:
    ANIMATIONS = ["fade", "slide", "scale", "rotate"]
    TRANSITIONS = ["crossfade", "dissolve", "wipe"]
    
    @staticmethod
    def apply_fade(frame: np.ndarray, progress: float, is_in: bool = True) -> np.ndarray:
        if is_in:
            alpha = progress
        else:
            alpha = 1.0 - progress
        return (frame * alpha).astype(np.uint8)
    
    @staticmethod
    def apply_slide(frame: np.ndarray, progress: float, direction: str = "left") -> np.ndarray:
        h, w = frame.shape[:2]
        offset = int(w * (1 - progress)) if direction == "left" else -int(w * (1 - progress))
        
        M = np.float32([[1, 0, offset], [0, 1, 0]])
        return cv2.warpAffine(frame, M, (w, h))
    
    @staticmethod
    def apply_scale(frame: np.ndarray, progress: float, center: bool = True) -> np.ndarray:
        h, w = frame.shape[:2]
        scale = 0.8 + 0.4 * progress
        
        if center:
            M = cv2.getRotationMatrix2D((w // 2, h // 2), 0, scale)
            return cv2.warpAffine(frame, M, (w, h))
        return frame
    
    @staticmethod
    def apply_rotate(frame: np.ndarray, progress: float) -> np.ndarray:
        h, w = frame.shape[:2]
        angle = 360 * progress
        M = cv2.getRotationMatrix2D((w // 2, h // 2), angle, 1.0)
        return cv2.warpAffine(frame, M, (w, h))
    
    @staticmethod
    def transition_crossfade(frame1: np.ndarray, frame2: np.ndarray, progress: float) -> np.ndarray:
        return cv2.addWeighted(frame1, 1 - progress, frame2, progress, 0)


class TextRenderer:
    DEFAULT_FONT_SIZE = 48
    DEFAULT_TEXT_COLOR = (255, 255, 255)
    DEFAULT_STROKE_COLOR = (0, 0, 0)
    DEFAULT_STROKE_WIDTH = 2
    
    def __init__(self):
        self._font_cache: Dict[tuple, Any] = {}
    
    def _get_font(self, size: int, font_family: str = "Arial") -> Any:
        cache_key = (font_family, size)
        if cache_key in self._font_cache:
            return self._font_cache[cache_key]
        
        try:
            font = ImageFont.truetype(font_family, size)
        except (IOError, OSError):
            font = ImageFont.load_default()
        
        self._font_cache[cache_key] = font
        return font
    
    def render_text(self, frame: np.ndarray, text: str, 
                    position: str = "bottom",
                    font_size: int = 48,
                    text_color: tuple = (255, 255, 255),
                    bg_color: Optional[tuple] = None,
                    padding: int = 20) -> np.ndarray:
        if not text:
            return frame
        
        h, w = frame.shape[:2]
        img = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
        draw = ImageDraw.Draw(img)
        
        font = self._get_font(font_size)
        
        bbox = draw.textbbox((0, 0), text, font=font)
        text_width = bbox[2] - bbox[0]
        text_height = bbox[3] - bbox[1]
        
        if position == "bottom":
            x = (w - text_width) // 2
            y = h - text_height - padding * 2
        elif position == "top":
            x = (w - text_width) // 2
            y = padding
        elif position == "center":
            x = (w - text_width) // 2
            y = (h - text_height) // 2
        else:
            x = (w - text_width) // 2
            y = h - text_height - padding * 2
        
        if bg_color:
            bg_x0 = x - padding
            bg_y0 = y - padding // 2
            bg_x1 = x + text_width + padding
            bg_y1 = y + text_height + padding // 2
            
            draw.rounded_rectangle(
                [bg_x0, bg_y0, bg_x1, bg_y1],
                radius=15,
                fill=bg_color + (200,) if len(bg_color) == 3 else bg_color
            )
        
        draw.text(
            (x, y),
            text,
            font=font,
            fill=text_color,
            stroke_width=self.DEFAULT_STROKE_WIDTH,
            stroke_fill=self.DEFAULT_STROKE_COLOR
        )
        
        return cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)


class HyperFramesRenderer:
    def __init__(self):
        self.animation_engine = AnimationEngine()
        self.text_renderer = TextRenderer()
        self.fps = settings.HYPERFRAMES_CONFIG.get("fps", 30)
        self.resolution = settings.HYPERFRAMES_CONFIG.get("resolution", "1080x1920")
        self.width, self.height = map(int, self.resolution.split("x"))
        self.codec = settings.HYPERFRAMES_CONFIG.get("codec", "h264")
        self.bitrate = settings.HYPERFRAMES_CONFIG.get("bitrate", "5M")
        
        self.output_dir = Path(settings.OUTPUT_DIR)
        self.temp_dir = Path(settings.TEMP_DIR)
        
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.temp_dir.mkdir(parents=True, exist_ok=True)
        
        self._mock_mode = not HAS_CV2
        if self._mock_mode:
            logger.warning("Running in mock mode. No actual video will be rendered.")
    
    def _parse_color(self, color_str: str) -> tuple:
        try:
            rgb = ImageColor.getrgb(color_str)
            return (rgb[2], rgb[1], rgb[0])
        except:
            return (26, 26, 46)
    
    def _create_gradient_background(self, bg_color: tuple, 
                                     gradient_type: str = "vertical") -> np.ndarray:
        bg_rgb = (bg_color[2], bg_color[1], bg_color[0])
        
        light_color = tuple(min(255, c + 40) for c in bg_rgb)
        dark_color = tuple(max(0, c - 20) for c in bg_rgb)
        
        if gradient_type == "vertical":
            gradient = np.linspace(0, 1, self.height)[:, np.newaxis]
            frame = np.zeros((self.height, self.width, 3), dtype=np.uint8)
            
            for i in range(3):
                frame[:, :, i] = (dark_color[i] * (1 - gradient) + 
                                   light_color[i] * gradient).astype(np.uint8)
        else:
            frame = np.full((self.height, self.width, 3), bg_color, dtype=np.uint8)
        
        return frame
    
    def _add_image_overlay(self, frame: np.ndarray, image_path: str, 
                           scale: float = 0.6, opacity: float = 1.0) -> np.ndarray:
        if not os.path.exists(image_path):
            return frame
        
        try:
            img = Image.open(image_path).convert("RGBA")
            
            target_size = int(min(self.width, self.height) * scale)
            img.thumbnail((target_size, target_size), Image.Resampling.LANCZOS)
            
            x = (self.width - img.width) // 2
            y = (self.height - img.height) // 2 - 50
            
            frame_img = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)).convert("RGBA")
            
            if img.mode == "RGBA":
                frame_img.paste(img, (x, y), img.split()[3])
            else:
                frame_img.paste(img, (x, y))
            
            return cv2.cvtColor(np.array(frame_img.convert("RGB")), cv2.COLOR_RGB2BGR)
        except Exception as e:
            logger.warning(f"Failed to add image overlay: {e}")
            return frame
    
    def _render_shot_frame(self, shot: ShotScript, frame_idx: int, 
                           total_frames: int, image_urls: List[str] = None) -> np.ndarray:
        progress = frame_idx / total_frames
        
        bg_color = self._parse_color(shot.bg_color)
        frame = self._create_gradient_background(bg_color)
        
        if image_urls and len(image_urls) > 0:
            local_image = self._download_or_use_local(image_urls[0])
            if local_image:
                frame = self._add_image_overlay(frame, local_image, scale=0.5)
        
        animation = shot.animation
        if animation == "fade":
            if progress < 0.3:
                frame = self.animation_engine.apply_fade(frame, progress / 0.3, is_in=True)
            elif progress > 0.7:
                frame = self.animation_engine.apply_fade(frame, (1 - progress) / 0.3, is_in=False)
        elif animation == "scale":
            scale_progress = 0.8 + 0.2 * abs(np.sin(progress * np.pi))
            frame = self.animation_engine.apply_scale(frame, scale_progress)
        elif animation == "slide":
            if progress < 0.5:
                frame = self.animation_engine.apply_slide(frame, progress * 2, direction="left")
        
        if shot.subtitle:
            style_config = getattr(shot, "style_config", {}) or {}
            font_size = style_config.get("font_size", 48)
            text_color = style_config.get("text_color", (255, 255, 255))
            subtitle_position = style_config.get("subtitle_position", "bottom")
            
            if isinstance(text_color, str):
                text_color = self._parse_color(text_color)
                text_color = (text_color[2], text_color[1], text_color[0])
            
            frame = self.text_renderer.render_text(
                frame,
                shot.subtitle,
                position=subtitle_position,
                font_size=font_size,
                text_color=text_color
            )
        
        return frame
    
    def _download_or_use_local(self, url_or_path: str) -> Optional[str]:
        if os.path.exists(url_or_path):
            return url_or_path
        
        local_path = self.temp_dir / f"img_{uuid.uuid4().hex[:8]}.jpg"
        return None
    
    async def render_storyboard(self, storyboard: Storyboard, 
                                  product: ProductInfo = None) -> RenderResult:
        render_id = f"render_{uuid.uuid4().hex[:12]}"
        logger.info(f"Starting render: {render_id} for storyboard: {storyboard.storyboard_id}")
        
        output_filename = f"{render_id}.mp4"
        output_path = str(self.output_dir / output_filename)
        
        if self._mock_mode:
            return self._mock_render_result(render_id, storyboard, output_path)
        
        try:
            fourcc = cv2.VideoWriter_fourcc(*'mp4v')
            video_writer = cv2.VideoWriter(
                output_path,
                fourcc,
                self.fps,
                (self.width, self.height)
            )
            
            if not video_writer.isOpened():
                raise HyperFramesRenderError("Failed to open video writer")
            
            total_duration = 0.0
            image_urls = product.image_urls if product else []
            
            for shot in storyboard.shots:
                shot_frames = int(shot.duration * self.fps)
                total_duration += shot.duration
                
                for frame_idx in range(shot_frames):
                    frame = self._render_shot_frame(shot, frame_idx, shot_frames, image_urls)
                    video_writer.write(frame)
            
            video_writer.release()
            
            file_size = os.path.getsize(output_path) if os.path.exists(output_path) else 0
            
            render_result = RenderResult(
                render_id=render_id,
                storyboard_id=storyboard.storyboard_id,
                product_id=storyboard.product_id,
                output_path=output_path,
                duration=total_duration,
                file_size=file_size,
                resolution=f"{self.width}x{self.height}",
                format="mp4",
                status="completed",
                completed_at=datetime.now()
            )
            
            logger.info(f"Render completed: {render_id}, output: {output_path}")
            return render_result
            
        except Exception as e:
            logger.error(f"Render failed: {str(e)}")
            return RenderResult(
                render_id=render_id,
                storyboard_id=storyboard.storyboard_id,
                product_id=storyboard.product_id,
                output_path=output_path,
                status="failed",
                error_message=str(e)
            )
    
    def _mock_render_result(self, render_id: str, storyboard: Storyboard, 
                            output_path: str) -> RenderResult:
        logger.info(f"[Mock Mode] Render would create: {output_path}")
        
        total_duration = sum(shot.duration for shot in storyboard.shots)
        
        return RenderResult(
            render_id=render_id,
            storyboard_id=storyboard.storyboard_id,
            product_id=storyboard.product_id,
            output_path=output_path,
            duration=total_duration,
            file_size=1024 * 1024,
            resolution=f"{self.width}x{self.height}",
            format="mp4",
            status="completed",
            completed_at=datetime.now()
        )
    
    def generate_hyperframes_code(self, storyboard: Storyboard) -> str:
        code_lines = [
            "# HyperFrames Video Script",
            f"# Generated for product: {storyboard.product_id}",
            f"# Resolution: {self.width}x{self.height}",
            f"# FPS: {self.fps}",
            "",
            "from hyperframes import Scene, Text, Image, Animation, Transition",
            "",
            f"scene = Scene(resolution=({self.width}, {self.height}), fps={self.fps})",
            "",
        ]
        
        for i, shot in enumerate(storyboard.shots):
            code_lines.extend([
                f"# Shot {shot.order}: {shot.shot_type}",
                f"shot_{i} = scene.add_shot(duration={shot.duration})",
                f"shot_{i}.set_background(color='{shot.bg_color}')",
            ])
            
            if shot.subtitle:
                code_lines.append(
                    f"shot_{i}.add_text('{shot.subtitle}', position='bottom', font_size=48)"
                )
            
            if shot.animation != "fade":
                code_lines.append(
                    f"shot_{i}.set_animation(Animation.{shot.animation.upper()})"
                )
            
            if i > 0:
                code_lines.append(
                    f"shot_{i-1}.set_transition(Transition.{shot.transition.upper()}, shot_{i})"
                )
            
            code_lines.append("")
        
        code_lines.extend([
            "# Render the video",
            f"scene.render(output='{storyboard.product_id}_video.mp4')",
        ])
        
        return "\n".join(code_lines)


hyperframes_renderer = HyperFramesRenderer()
