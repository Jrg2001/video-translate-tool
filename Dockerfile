FROM python:3.11-slim

LABEL org.opencontainers.image.source="https://github.com/Jrg2001/video-translate-tool" \
      org.opencontainers.image.description="视频字幕翻译工具：语音识别、翻译、生成字幕、合成视频" \
      org.opencontainers.image.licenses="MIT"

# 系统依赖：FFmpeg、中日韩字体
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    fonts-noto-cjk \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# 先只复制依赖文件，利用 Docker layer 缓存
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 再复制项目文件
COPY . .

# Streamlit 默认端口
EXPOSE 8501

# 网页能正常响应时，docker ps 会显示 healthy
HEALTHCHECK --interval=10s --timeout=5s --start-period=60s \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8501/_stcore/health')"]

# headless=true 禁用浏览器自动打开，适合服务器部署
CMD ["streamlit", "run", "app.py", \
     "--server.port=8501", \
     "--server.address=0.0.0.0", \
     "--server.headless=true"]
